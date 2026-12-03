"""Web Push notifications to the iPhone Home Screen app (iOS 16.4+), sent from the Mac mini.

No Apple developer account is needed: the phone gives the app a push "subscription" (an address at
Apple's push service), the server signs each message with its own VAPID key, and Apple delivers it.

What Bruce notifies about (and nothing else):
  - a reply arrived on a scheduling task and Bruce has a next step for approval
  - the calendar check found changes to review (never when it found nothing)
  - the morning briefing is ready

Lock-screen text stays short and generic: a headline only. Names, amounts and email contents are
never put in a notification; they're in the app after it's opened.
"""
import base64
import json
import logging
import os
import threading
import time
from typing import Callable

log = logging.getLogger("agent.push")

KEYCHAIN_SERVICE = "personal-agent"
KEYCHAIN_ACCOUNT = "web-push-vapid-key"

# Short, generic headlines (what shows on the lock screen). `tag` replaces an older alert of the
# same kind instead of stacking; `url` is where tapping opens the app.
def scheduling_reply() -> dict:
    return {"title": "Bruce", "body": "A reply came in on something I'm scheduling. Tap to review.",
            "tag": "scheduling", "url": "/?tab=chat"}


def calendar_changes(count: int) -> dict:
    noun = "change" if count == 1 else "changes"
    return {"title": "Bruce", "body": f"I found {count} calendar {noun} for you to review.",
            "tag": "calendar-check", "url": "/?tab=chat"}


def morning_ready() -> dict:
    return {"title": "Bruce", "body": "Your morning briefing is ready.",
            "tag": "morning", "url": "/?tab=morning"}


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _load_or_create_private_pem() -> str:
    """The server's VAPID signing key: WEBPUSH_VAPID_KEY (PEM) if set, else the macOS Keychain,
    created on first use. Changing it means every phone has to turn notifications on again."""
    if os.environ.get("WEBPUSH_VAPID_KEY"):
        return os.environ["WEBPUSH_VAPID_KEY"]
    import keyring
    pem = keyring.get_password(KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT)
    if pem:
        return pem
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    keyring.set_password(KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT, pem)
    log.info("created a new web push key in the Keychain")
    return pem


def public_key_b64(private_pem: str) -> str:
    """The applicationServerKey the browser needs: the raw uncompressed P-256 public point."""
    from cryptography.hazmat.primitives import serialization
    key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    raw = key.public_key().public_bytes(serialization.Encoding.X962,
                                        serialization.PublicFormat.UncompressedPoint)
    return _b64url(raw)


def _webpush_send(subscription: dict, payload: str, private_pem: str, contact: str) -> int:
    """Send one message; returns the push service's HTTP status (201 = accepted)."""
    from py_vapid import Vapid
    from pywebpush import WebPushException, webpush
    try:
        resp = webpush(subscription_info=subscription, data=payload,
                       vapid_private_key=Vapid.from_pem(private_pem.encode()),
                       vapid_claims={"sub": contact}, ttl=12 * 3600, timeout=15)
        return resp.status_code
    except WebPushException as exc:
        if exc.response is not None:
            return exc.response.status_code
        raise


class Pusher:
    """Keeps the phone subscriptions and sends to all of them. Never raises: a failed notification
    must not break the briefing, the calendar check or a chat turn."""

    def __init__(self, db, contact: str = "", send: Callable | None = None,
                 key_loader: Callable[[], str] = _load_or_create_private_pem):
        self.db = db
        self.contact = contact or "mailto:bruce@example.com"
        self._send = send or _webpush_send
        self._key_loader = key_loader
        self._pem: str | None = None
        self._lock = threading.Lock()

    def _key(self) -> str:
        with self._lock:
            if self._pem is None:
                self._pem = self._key_loader()
            return self._pem

    def public_key(self) -> str:
        return public_key_b64(self._key())

    def notify(self, message: dict) -> int:
        """Send to every subscribed device; returns how many accepted it. Subscriptions the push
        service says are gone (404/410) are removed."""
        subs = self.db.push_subscriptions()
        if not subs:
            return 0
        try:
            pem = self._key()
        except Exception:
            log.exception("no web push key; notification not sent")
            return 0
        payload = json.dumps({**message, "sent_at": int(time.time())})
        sent = 0
        for sub in subs:
            info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
            try:
                status = self._send(info, payload, pem, self.contact)
            except Exception:
                log.exception("push to one device failed")
                continue
            if status in (404, 410):
                self.db.remove_push_subscription(sub["endpoint"])
            elif 200 <= status < 300:
                sent += 1
            else:
                log.warning("push service answered %s", status)
        return sent
