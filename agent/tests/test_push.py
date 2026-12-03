import json
import time

from fastapi.testclient import TestClient

from app import push as push_mod
from app.assistant import Assistant
from app.config import Settings
from app.db import Database
from app.main import create_app
from tests.fakes import FakeLLM

AUTH = {"Authorization": "Bearer secret"}
SUB = {"endpoint": "https://web.push.apple.com/abc", "keys": {"p256dh": "pk", "auth": "ak"}}


def make_key() -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


class Recorder:
    """Stands in for Apple's push service."""

    def __init__(self, status=201):
        self.status = status
        self.sent = []

    def __call__(self, sub, payload, pem, contact):
        self.sent.append((sub["endpoint"], json.loads(payload)))
        return self.status


def pusher_for(db, status=201):
    rec = Recorder(status)
    pem = make_key()
    return push_mod.Pusher(db, "mailto:t@example.com", send=rec, key_loader=lambda: pem), rec


def settings(tmp_path, **kw):
    return Settings(token="secret", dry_run=True, max_trash_per_run=1, lookback_hours=24, triage_at="",
                    data_dir=tmp_path, briefing_at="", morning_at="", followup_check_minutes=0, **kw)


def test_public_key_is_raw_p256_point(tmp_path):
    p, _ = pusher_for(Database(tmp_path / "db.sqlite3"))
    key = p.public_key()
    import base64
    raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    assert len(raw) == 65 and raw[0] == 4


def test_notify_sends_to_each_device_and_drops_dead_ones(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    p, rec = pusher_for(db)
    assert p.notify(push_mod.morning_ready()) == 0 and rec.sent == []   # nobody subscribed yet
    db.add_push_subscription("https://a", "pk", "ak")
    db.add_push_subscription("https://b", "pk", "ak")
    assert p.notify(push_mod.morning_ready()) == 2
    assert rec.sent[0][1]["body"] == "Your morning briefing is ready."
    rec.status = 410   # phone uninstalled the app / turned notifications off
    assert p.notify(push_mod.morning_ready()) == 0
    assert db.push_subscriptions() == []


def test_notify_never_raises(tmp_path):
    db = Database(tmp_path / "db.sqlite3")
    db.add_push_subscription("https://a", "pk", "ak")

    def boom(*a):
        raise OSError("network down")
    p = push_mod.Pusher(db, send=boom, key_loader=make_key)
    assert p.notify(push_mod.morning_ready()) == 0
    p = push_mod.Pusher(db, send=boom, key_loader=lambda: (_ for _ in ()).throw(RuntimeError("no keychain")))
    assert p.notify(push_mod.morning_ready()) == 0


def test_lock_screen_text_is_short_and_generic():
    for m in (push_mod.scheduling_reply(), push_mod.calendar_changes(1), push_mod.calendar_changes(3),
              push_mod.morning_ready()):
        assert m["title"] == "Bruce" and len(m["body"]) <= 70 and m["url"].startswith("/?tab=")
    assert push_mod.calendar_changes(1)["body"] == "I found 1 calendar change for you to review."
    assert push_mod.calendar_changes(2)["body"] == "I found 2 calendar changes for you to review."


def test_subscribe_test_and_unsubscribe_endpoints(tmp_path):
    db = Database(tmp_path / "agent.sqlite3")
    p, rec = pusher_for(db)
    with TestClient(create_app(settings(tmp_path), db=db, llm=FakeLLM(), pusher=p)) as c:
        assert c.get("/api/push/key").status_code == 401
        assert c.post("/api/push/subscribe", json=SUB).status_code == 401
        assert c.get("/api/push/key", headers=AUTH).json()["public_key"] == p.public_key()
        assert c.post("/api/push/subscribe", json={**SUB, "endpoint": "http://x"}, headers=AUTH).status_code == 400
        assert c.post("/api/push/subscribe", json=SUB, headers=AUTH).status_code == 200
        assert c.post("/api/push/subscribe", json=SUB, headers=AUTH).status_code == 200   # idempotent
        assert len(db.push_subscriptions()) == 1
        assert c.post("/api/push/test", headers=AUTH).json() == {"sent": 1}
        assert rec.sent[-1][1]["body"] == "Notifications are on."
        assert c.post("/api/push/unsubscribe", json={"endpoint": SUB["endpoint"]}, headers=AUTH).status_code == 200
        assert db.push_subscriptions() == []


def test_hub_token_cannot_subscribe(tmp_path):
    db = Database(tmp_path / "agent.sqlite3")
    p, _ = pusher_for(db)
    s = settings(tmp_path, hub_token="kitchen")
    with TestClient(create_app(s, db=db, llm=FakeLLM(), pusher=p)) as c:
        r = c.post("/api/push/subscribe", json=SUB, headers={"Authorization": "Bearer kitchen"})
        assert r.status_code == 401


def test_scheduling_reply_notifies_only_when_a_reply_arrived(tmp_path, monkeypatch):
    db = Database(tmp_path / "agent.sqlite3")
    db.add_push_subscription(SUB["endpoint"], "pk", "ak")
    p, rec = pusher_for(db)
    turns = {"n": 0}
    monkeypatch.setattr(Assistant, "check_scheduling_replies", lambda self: turns["n"])
    monkeypatch.setattr(Database, "active_tasks", lambda self: [{"id": 1}])
    from tests.test_assistant import FakeClaude
    with TestClient(create_app(settings(tmp_path), db=db, llm=FakeLLM(), pusher=p,
                               claude=FakeClaude([]))) as c:
        assert c.post("/api/followups/check", headers=AUTH).json()["turns"] == 0
        assert rec.sent == []
        turns["n"] = 1
        assert c.post("/api/followups/check", headers=AUTH).json()["turns"] == 1
        assert [m["tag"] for _, m in rec.sent] == ["scheduling"]


def _run_calendar_check(c):
    assert c.post("/api/calendar-check/run", headers=AUTH).status_code == 202
    for _ in range(100):
        st = c.get("/api/calendar-check", headers=AUTH).json()
        if not st["running"] and (st["last"] or st["error"]):
            return st
        time.sleep(0.05)
    raise AssertionError("calendar check never finished")


def test_calendar_check_notifies_with_count_and_stays_quiet_when_nothing_found(tmp_path, monkeypatch):
    from tests.test_assistant import FakeCal, FakeClaude, FakeMail, text, tool
    from app import calcheck
    monkeypatch.setattr(calcheck, "gather_note", lambda *a, **k: "[App update: calendar check]")
    db = Database(tmp_path / "agent.sqlite3")
    db.add_push_subscription(SUB["endpoint"], "pk", "ak")
    p, rec = pusher_for(db)
    claude = FakeClaude([
        text("Nothing to change."),                                        # first check: nothing
        tool("propose_email", {"to": ["a@b.com"], "subject": "s", "body": "b", "reply_to_message_id": ""}),
        tool("propose_email", {"to": ["c@d.com"], "subject": "s", "body": "b", "reply_to_message_id": ""}),
        text("Two things to review."),                                     # second check: two cards
    ])
    with TestClient(create_app(settings(tmp_path), db=db, gmail=FakeMail(), calendar=FakeCal(),
                               llm=FakeLLM(), pusher=p, claude=claude)) as c:
        assert _run_calendar_check(c)["error"] is None
        assert rec.sent == []
        assert _run_calendar_check(c)["error"] is None
        assert [m["body"] for _, m in rec.sent] == ["I found 2 calendar changes for you to review."]


def test_morning_briefing_notifies_when_ready(tmp_path):
    from tests.test_assistant import FakeClaude
    from tests.test_morning import FULL, Mail, final
    db = Database(tmp_path / "agent.sqlite3")
    db.add_push_subscription(SUB["endpoint"], "pk", "ak")
    p, rec = pusher_for(db)
    s = settings(tmp_path, calendar_check=False)
    with TestClient(create_app(s, db=db, gmail=Mail({}), llm=FakeLLM(), claude=FakeClaude([final(FULL)]),
                               pusher=p)) as c:
        assert c.post("/api/morning/run", headers=AUTH).status_code == 202
        for _ in range(100):
            if rec.sent:
                break
            time.sleep(0.05)
        assert [m["tag"] for _, m in rec.sent] == ["morning"]
