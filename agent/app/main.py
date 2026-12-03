"""FastAPI app. Bind it to 127.0.0.1 and expose it only through `tailscale serve`."""
import asyncio
import datetime as dt
import hashlib
import contextlib
import logging
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import service
from .config import Settings, load_settings
from .db import Database
from . import briefing as briefing_mod
from . import budget_service
from . import morning as morning_mod
from . import hub as hub_mod
from . import calcheck
from . import push as push_mod
from . import mealplan
from .assistant import Assistant
from .llm import LocalLLM
from .scheduler import daily, weekday_number

STATIC = Path(__file__).parent / "static"
log = logging.getLogger("agent")


class TriageRequest(BaseModel):
    dry_run: bool = True


class ChatRequest(BaseModel):
    text: str


class ApproveRequest(BaseModel):
    mode: str = "send"   # send | draft (emails only)


class BudgetSettings(BaseModel):
    target_price: float | None = None
    down_pct: float | None = None
    closing_pct: float | None = None
    cushion: float | None = None
    target_date: str | None = None
    borrow_amount: float | None = None     # planned securities-backed loan (or other borrowing)
    borrow_rate: float | None = None       # annual rate as a fraction, e.g. 0.065
    sale_proceeds: float | None = None     # expected net cash from selling the condo (if no price given)
    condo_price: float | None = None       # expected condo sale price
    condo_cost_pct: float | None = None    # selling costs as a fraction, e.g. 0.06
    condo_loan_balance: float | None = None  # used when the mortgage account isn't connected


class AccountFlags(BaseModel):
    is_house: bool | None = None
    hidden: bool | None = None
    is_condo_loan: bool | None = None


class LimitRequest(BaseModel):
    category: str
    monthly_limit: float | None = None


class MerchantRequest(BaseModel):
    merchant: str
    category: str


class SubscriptionMark(BaseModel):
    merchant: str
    status: str | None = None   # keep | cancel | unsure; None clears it


class ImportRequest(BaseModel):
    account_name: str
    csv: str


class GroceryRequest(BaseModel):
    item: str


class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscription(BaseModel):
    endpoint: str
    keys: PushKeys


class PushEndpoint(BaseModel):
    endpoint: str


def create_app(settings: Settings | None = None, gmail=None, db: Database | None = None,
               llm: LocalLLM | None = None, calendar=None, claude=None, slack=None,
               simplefin=None, todoist=None, pusher=None) -> FastAPI:
    settings = settings or load_settings()
    db = db or Database(settings.db_path)
    if not settings.token:
        raise RuntimeError("AGENT_TOKEN is not set; refusing to start without auth.")
    if settings.hub_token and secrets.compare_digest(settings.hub_token, settings.token):
        raise RuntimeError("HUB_TOKEN must be different from AGENT_TOKEN (the kitchen screen must not "
                           "be able to open Bruce, the budget or the inbox).")
    injected = {"gmail": gmail, "calendar": calendar, "todoist": todoist}
    pusher = pusher or push_mod.Pusher(db, settings.webpush_contact)

    async def send_push(message: dict) -> None:
        """Notify the phone(s) without ever failing the job that triggered it."""
        try:
            await asyncio.to_thread(pusher.notify, message)
        except Exception:
            log.exception("push notification failed")

    def get_gmail():
        nonlocal gmail
        if gmail is None:  # lazy: the app (and UI) works before Google sign-in is done
            from .auth_google import load_credentials
            from .gmail_client import GoogleGmail
            gmail = GoogleGmail(load_credentials())
        return gmail

    def require_auth(authorization: str = Header(default="")) -> None:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(token, settings.token):
            raise HTTPException(status_code=401, detail="unauthorized")

    llm = llm or LocalLLM(settings.ollama_url, settings.ollama_model)

    def get_calendar():
        nonlocal calendar
        if calendar is None:
            from .auth_google import CALENDAR_SCOPE, load_credentials
            from .calendar_client import GoogleCalendar
            calendar = GoogleCalendar(load_credentials(require=CALENDAR_SCOPE), settings.timezone)
        return calendar

    def get_claude():
        nonlocal claude
        if claude is None:
            from .secrets import anthropic_key
            key = anthropic_key()
            if not key:
                raise RuntimeError("No Anthropic API key yet. On the Mac mini run: "
                                   "python -m app.secrets set-anthropic-key")
            import anthropic
            claude = anthropic.Anthropic(api_key=key)
        return claude

    def get_slack():
        nonlocal slack
        if slack is None:
            from .secrets import slack_token
            from .slack_client import SlackClient
            token = slack_token()
            if not token:
                return None
            slack = SlackClient(token)
        return slack

    def get_todoist():
        """A Todoist client, or None when no token has been saved yet."""
        if injected["todoist"] is not None:
            return injected["todoist"]
        from .secrets import todoist_token
        from .todoist_client import Todoist
        token = todoist_token()
        return Todoist(token) if token else None

    def get_assistant() -> Assistant:
        return Assistant(get_claude(), db, get_gmail, get_calendar, settings, get_todoist)

    class HubSources:
        """Fresh Google clients for every hub request: the Google client library isn't safe to
        share across threads, and the kitchen screen and phones can load at the same time."""

        @staticmethod
        def calendar():
            if injected["calendar"] is not None:
                return injected["calendar"]
            from .auth_google import CALENDAR_SCOPE, load_credentials
            from .calendar_client import GoogleCalendar
            return GoogleCalendar(load_credentials(require=CALENDAR_SCOPE), settings.timezone)

        @staticmethod
        def gmail():
            if injected["gmail"] is not None:
                return injected["gmail"]
            from .auth_google import load_credentials
            from .gmail_client import GoogleGmail
            return GoogleGmail(load_credentials())

        todoist = staticmethod(get_todoist)

    names = [n.strip() for n in settings.todoist_projects.split(",")]
    names += ["Family", "Cece", "Groceries", "Dinners"][len(names):]
    hub_cfg = hub_mod.HubConfig(
        timezone=settings.timezone,
        aliases=hub_mod.parse_aliases(settings.hub_aliases),
        hide_words=hub_mod.parse_hide(settings.hub_hide),
        projects=dict(zip(("family", "cece", "groceries", "dinners"), names[:4])),
        skip_calendars=tuple(c.strip() for c in settings.hub_skip_calendars.split(",") if c.strip()),
    )

    def require_hub(authorization: str = Header(default="")) -> None:
        """The hub accepts its own HUB_TOKEN (kitchen screen, Phillip's phone) or AGENT_TOKEN."""
        scheme, _, token = authorization.partition(" ")
        ok = scheme.lower() == "bearer" and token and (
            secrets.compare_digest(token, settings.token)
            or (settings.hub_token and secrets.compare_digest(token, settings.hub_token)))
        if not ok:
            raise HTTPException(status_code=401, detail="unauthorized")

    morning_state = {"running": False, "error": None}

    def get_simplefin():
        nonlocal simplefin
        if simplefin is None:
            from .secrets import simplefin_access_url
            from .simplefin import SimpleFINClient
            url = simplefin_access_url()
            if not url:
                raise RuntimeError("Bank feed not connected yet. On the Mac mini run: "
                                   "python -m app.secrets set-simplefin")
            simplefin = SimpleFINClient(url)
        return simplefin

    budget_state = {"running": False, "error": None}

    async def check_followups_once() -> int:
        if not db.active_tasks():
            return 0
        async with chat_lock:   # never at the same time as a chat turn
            turns = await asyncio.to_thread(get_assistant().check_scheduling_replies)
        if turns:
            await send_push(push_mod.scheduling_reply())
        return turns

    async def watch_followups():
        while True:
            await asyncio.sleep(settings.followup_check_minutes * 60)
            try:
                await check_followups_once()
            except Exception:  # e.g. no API key yet, Google sign-in expired; try again next round
                log.exception("follow-up check failed")

    async def run_budget_sync():
        if budget_state["running"]:
            return
        budget_state.update(running=True, error=None)
        try:
            await asyncio.to_thread(budget_service.sync, get_simplefin(), db, llm)
        except Exception as exc:  # shown in the app
            log.warning("budget sync failed: %s", exc)
            budget_state["error"] = str(exc)[:300]
        finally:
            budget_state["running"] = False

    async def run_morning():
        if morning_state["running"]:
            return
        morning_state.update(running=True, error=None)
        try:
            gathered = await asyncio.to_thread(morning_mod.gather, get_gmail, get_slack)
            await asyncio.to_thread(morning_mod.build, get_claude(), db, settings.claude_model,
                                    settings.morning_effort, settings.timezone, settings.morning_about,
                                    gathered, settings.morning_company)
            await send_push(push_mod.morning_ready())
        except Exception as exc:  # shown in the app; never crashes the server
            log.exception("morning briefing failed")
            morning_state["error"] = str(exc)[:300]
        finally:
            morning_state["running"] = False
        if settings.calendar_check:
            await run_calendar_check()

    calcheck_state = {"running": False, "error": None, "last": None}

    async def run_calendar_check():
        """Bruce compares the last day's family/school/appointment email with the next 30 days of
        calendar and puts each suggested add/change/removal in the Bruce tab as a card."""
        if calcheck_state["running"]:
            return
        calcheck_state.update(running=True, error=None)
        try:
            note = await asyncio.to_thread(calcheck.gather_note, get_gmail(), get_calendar(), settings, db)
            before = db.max_proposal_id()
            async with chat_lock:
                await asyncio.to_thread(get_assistant().notify, note)
            found = db.pending_proposals_after(before)
            if found:   # never a "nothing found" alert
                await send_push(push_mod.calendar_changes(found))
            calcheck_state["last"] = dt.datetime.now().isoformat(timespec="minutes")
        except Exception as exc:
            log.exception("calendar check failed")
            calcheck_state["error"] = str(exc)[:300]
        finally:
            calcheck_state["running"] = False

    mealplan_state = {"running": False, "error": None, "last": None}

    async def run_meal_plan():
        """Friday: Bruce proposes next week's dinners as a card, then a push asks for approval."""
        if mealplan_state["running"]:
            return
        mealplan_state.update(running=True, error=None)
        try:
            before = db.max_proposal_id()
            async with chat_lock:
                await asyncio.to_thread(get_assistant().notify, mealplan.FRIDAY_NOTE)
            if any(p["id"] > before for p in db.pending_proposals_of_kind("meal_plan")):
                await send_push(mealplan.PUSH)
            else:
                mealplan_state["error"] = "Bruce didn't propose a plan this time."
            mealplan_state["last"] = dt.datetime.now().isoformat(timespec="minutes")
        except Exception as exc:
            log.exception("meal plan failed")
            mealplan_state["error"] = str(exc)[:300]
        finally:
            mealplan_state["running"] = False

    chat_lock = asyncio.Lock()
    triage_lock = asyncio.Lock()
    briefing_state = {"running": False, "error": None}

    async def run_briefing():
        if briefing_state["running"]:
            return
        briefing_state.update(running=True, error=None)
        try:
            await asyncio.to_thread(briefing_mod.build_briefing, get_gmail(), db, llm,
                                    1, settings.briefing_max_items)
        except Exception as exc:  # surfaced in the app, never crashes the server
            log.exception("briefing failed")
            briefing_state["error"] = str(exc)[:300]
        finally:
            briefing_state["running"] = False

    async def run_locked(dry_run: bool | None):
        async with triage_lock:  # never two triage runs at once
            return await asyncio.to_thread(service.run_triage, get_gmail(), db, settings, dry_run)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        tasks = []
        if settings.triage_at:
            async def nightly():
                await run_locked(None)
            tasks.append(asyncio.create_task(daily(settings.triage_at, nightly)))
        if settings.morning_at:
            tasks.append(asyncio.create_task(daily(settings.morning_at, run_morning)))
        if settings.followup_check_minutes > 0:
            tasks.append(asyncio.create_task(watch_followups()))
        if settings.budget_sync_at:
            try:
                sync_day = weekday_number(settings.budget_sync_day)
            except ValueError:
                log.warning("BUDGET_SYNC_DAY=%r isn't a day of the week; syncing daily", settings.budget_sync_day)
                sync_day = None
            tasks.append(asyncio.create_task(daily(settings.budget_sync_at, run_budget_sync, sync_day)))
        if settings.meal_plan_at:
            try:
                meal_day = weekday_number(settings.meal_plan_day)
            except ValueError:
                log.warning("MEAL_PLAN_DAY=%r isn't a day of the week; using Friday", settings.meal_plan_day)
                meal_day = 4
            tasks.append(asyncio.create_task(daily(settings.meal_plan_at, run_meal_plan, meal_day)))
        if settings.briefing_enabled and settings.briefing_at:
            tasks.append(asyncio.create_task(daily(settings.briefing_at, run_briefing)))
        yield
        for t in tasks:
            t.cancel()

    app = FastAPI(title="Personal Agent", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def no_stale_app(request, call_next):
        # Make the phone re-check the app's files on every load (a cheap 304 when unchanged).
        # Without this, iOS can keep an old app.js after an update and pair it with new HTML.
        response = await call_next(request)
        if not request.url.path.startswith("/api/") and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/api/health")
    def health():
        return {"ok": True}

    # --- push notifications (Bruce's alerts to the Home Screen app) -------------------------
    @app.get("/api/push/key", dependencies=[Depends(require_auth)])
    def push_key():
        try:
            return {"public_key": pusher.public_key()}
        except Exception as exc:
            log.exception("web push key unavailable")
            raise HTTPException(status_code=503, detail=f"Notifications aren't available: {exc}")

    @app.post("/api/push/subscribe", dependencies=[Depends(require_auth)])
    def push_subscribe(sub: PushSubscription):
        if not sub.endpoint.startswith("https://"):
            raise HTTPException(status_code=400, detail="bad push endpoint")
        db.add_push_subscription(sub.endpoint, sub.keys.p256dh, sub.keys.auth)
        return {"ok": True}

    @app.post("/api/push/unsubscribe", dependencies=[Depends(require_auth)])
    def push_unsubscribe(req: PushEndpoint):
        db.remove_push_subscription(req.endpoint)
        return {"ok": True}

    @app.post("/api/push/test", dependencies=[Depends(require_auth)])
    async def push_test():
        sent = await asyncio.to_thread(pusher.notify, {
            "title": settings.assistant_name, "body": "Notifications are on.",
            "tag": "test", "url": "/?tab=chat"})
        return {"sent": sent}

    @app.get("/api/status", dependencies=[Depends(require_auth)])
    def status():
        return {"dry_run_default": settings.dry_run, "last_run": db.last_run(),
                "schedule": settings.triage_at or None, "assistant_name": settings.assistant_name}

    @app.post("/api/triage/run", dependencies=[Depends(require_auth)])
    async def triage_run(req: TriageRequest):
        try:
            result = await run_locked(req.dry_run)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return result.__dict__

    @app.get("/api/actions", dependencies=[Depends(require_auth)])
    def actions(limit: int = 100, action: str | None = None):
        return db.recent_actions(min(limit, 500), action)

    @app.post("/api/actions/{action_id}/undo", dependencies=[Depends(require_auth)])
    def undo(action_id: int):
        try:
            return service.undo(get_gmail(), db, action_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="no such action")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/briefing", dependencies=[Depends(require_auth)])
    def get_briefing():
        return {"briefing": db.latest_briefing(), **briefing_state}

    @app.post("/api/briefing/run", status_code=202, dependencies=[Depends(require_auth)])
    async def start_briefing():
        if not briefing_state["running"]:
            asyncio.create_task(run_briefing())
        return {"started": True}

    @app.get("/api/morning", dependencies=[Depends(require_auth)])
    def get_morning():
        return {"briefing": db.latest_morning(), **morning_state, "schedule": settings.morning_at or None}

    @app.post("/api/morning/run", status_code=202, dependencies=[Depends(require_auth)])
    async def start_morning():
        if not morning_state["running"]:
            asyncio.create_task(run_morning())
        return {"started": True}

    # --- budget (local only) ---------------------------------------------------------------
    @app.get("/api/budget", dependencies=[Depends(require_auth)])
    def budget_summary():
        return {**budget_service.summary(db), **budget_state}

    @app.post("/api/budget/sync", status_code=202, dependencies=[Depends(require_auth)])
    async def budget_sync():
        if not budget_state["running"]:
            asyncio.create_task(run_budget_sync())
        return {"started": True}

    @app.post("/api/budget/settings", dependencies=[Depends(require_auth)])
    def budget_settings(req: BudgetSettings):
        values = {k: v for k, v in req.model_dump().items() if v is not None}
        if "target_date" in values:
            try:
                dt.date.fromisoformat(values["target_date"])
            except ValueError:
                raise HTTPException(status_code=400, detail="target_date must be YYYY-MM-DD")
        for k in ("down_pct", "closing_pct", "borrow_rate", "condo_cost_pct"):
            if k in values and not 0 <= values[k] <= 1:
                raise HTTPException(status_code=400, detail=f"{k} must be between 0 and 1")
        db.set_fin_settings(values)
        return budget_service.summary(db)

    @app.post("/api/budget/accounts/{account_id}", dependencies=[Depends(require_auth)])
    def budget_account(account_id: str, req: AccountFlags):
        if not db.set_fin_account_flags(account_id, req.is_house, req.hidden, req.is_condo_loan):
            raise HTTPException(status_code=404, detail="no such account")
        return budget_service.summary(db)

    @app.post("/api/budget/limits", dependencies=[Depends(require_auth)])
    def budget_limit(req: LimitRequest):
        if req.category not in budget_service.budget.SPEND_CATEGORIES:
            raise HTTPException(status_code=400, detail="unknown category")
        db.set_fin_limit(req.category, req.monthly_limit)
        return budget_service.summary(db)

    @app.post("/api/budget/merchant", dependencies=[Depends(require_auth)])
    def budget_merchant(req: MerchantRequest):
        if req.category not in budget_service.budget.CATEGORIES:
            raise HTTPException(status_code=400, detail="unknown category")
        db.set_merchant_category(req.merchant, req.category, "user")
        return budget_service.summary(db)

    @app.post("/api/budget/subscription", dependencies=[Depends(require_auth)])
    def budget_subscription(req: SubscriptionMark):
        try:
            budget_service.mark_subscription(db, req.merchant[:200], req.status)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return budget_service.summary(db)

    @app.post("/api/budget/import", dependencies=[Depends(require_auth)])
    async def budget_import(req: ImportRequest):
        if len(req.csv) > 5_000_000:
            raise HTTPException(status_code=400, detail="file too large")
        try:
            result = await asyncio.to_thread(budget_service.import_csv, db, llm, req.account_name, req.csv)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {"imported": result, **budget_service.summary(db)}

    @app.get("/api/budget/transactions", dependencies=[Depends(require_auth)])
    def budget_transactions(month: str, category: str | None = None):
        return budget_service.transactions(db, month, category)

    @app.get("/api/chat", dependencies=[Depends(require_auth)])
    def chat_transcript():
        try:
            return get_assistant().transcript()
        except RuntimeError as exc:
            return {"conversation_id": None, "items": [], "setup": str(exc)}

    @app.post("/api/chat", dependencies=[Depends(require_auth)])
    async def chat_send(req: ChatRequest):
        if len(req.text) > 4000:
            raise HTTPException(status_code=400, detail="message too long")
        async with chat_lock:   # one turn at a time
            try:
                assistant = get_assistant()
                out = await asyncio.to_thread(assistant.send, req.text)
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
            except Exception as exc:
                log.exception("chat turn failed")
                raise HTTPException(status_code=502, detail=f"The assistant hit an error: {str(exc)[:200]}")
        return {**out, **assistant.transcript(out["conversation_id"])}

    @app.post("/api/followups/check", dependencies=[Depends(require_auth)])
    async def followups_check():
        try:
            return {"turns": await check_followups_once()}
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/api/chat/new", dependencies=[Depends(require_auth)])
    def chat_new():
        try:
            return get_assistant().new_chat()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/api/proposals/{proposal_id}/approve", dependencies=[Depends(require_auth)])
    async def proposal_approve(proposal_id: int, req: ApproveRequest):
        try:
            return await asyncio.to_thread(get_assistant().approve, proposal_id, req.mode)
        except KeyError:
            raise HTTPException(status_code=404, detail="no such proposal")
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Couldn't complete it: {str(exc)[:200]}")

    @app.post("/api/proposals/{proposal_id}/reject", dependencies=[Depends(require_auth)])
    def proposal_reject(proposal_id: int):
        try:
            return get_assistant().reject(proposal_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="no such proposal")
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.get("/")
    def index():
        # Version the asset URLs by file contents, so a new app.js is never confused with an old one.
        html = (STATIC / "index.html").read_text()
        for name in ("style.css", "app.js"):
            digest = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:10]
            html = html.replace(f"/static/{name}\"", f"/static/{name}?v={digest}\"")
        return HTMLResponse(html)

    # --- family hub (live; nothing stored) -------------------------------------------------
    @app.get("/hub")
    def hub_page():
        html = (STATIC / "hub.html").read_text()
        for name in ("hub.css", "hub.js"):
            digest = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:10]
            html = html.replace(f"/static/{name}\"", f"/static/{name}?v={digest}\"")
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/api/hub", dependencies=[Depends(require_hub)])
    async def hub_data(week: int = 0, start: str = ""):
        # start=today: the 7 days from today (used by the small-screen Today view)
        data = await asyncio.to_thread(hub_mod.build, HubSources, hub_cfg, week, None, start == "today")
        return JSONResponse(data, headers={"Cache-Control": "no-store"})

    @app.post("/api/hub/tasks/{task_id}/close", dependencies=[Depends(require_hub)])
    async def hub_close(task_id: str):
        t = get_todoist()
        if t is None:
            raise HTTPException(status_code=409, detail="Todoist isn't connected yet.")

        def close():
            # Only tasks in the hub's own projects can be checked off from the kitchen screen.
            allowed = set(t.project_ids(list(hub_cfg.projects.values())).values())
            if str(t.task(task_id).get("project_id")) not in {str(a) for a in allowed}:
                raise PermissionError
            t.close(task_id)
        try:
            await asyncio.to_thread(close)
        except PermissionError:
            raise HTTPException(status_code=403, detail="not a hub task")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)[:200])
        return {"ok": True}

    @app.post("/api/hub/groceries", dependencies=[Depends(require_hub)])
    async def hub_add_grocery(req: GroceryRequest):
        item = " ".join(req.item.split())[:120]
        if not item:
            raise HTTPException(status_code=400, detail="empty item")
        t = get_todoist()
        if t is None:
            raise HTTPException(status_code=409, detail="Todoist isn't connected yet.")

        def add():
            pid = t.project_ids([hub_cfg.projects["groceries"]]).get(hub_cfg.projects["groceries"])
            if not pid:
                raise RuntimeError(f"No Todoist project named {hub_cfg.projects['groceries']!r}.")
            t.add(item, pid)
        try:
            await asyncio.to_thread(add)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)[:200])
        return {"ok": True}

    @app.post("/api/meal-plan/run", status_code=202, dependencies=[Depends(require_auth)])
    async def meal_plan_run():
        if not mealplan_state["running"]:
            asyncio.create_task(run_meal_plan())
        return {"started": True}

    @app.get("/api/meal-plan", dependencies=[Depends(require_auth)])
    def meal_plan_status():
        return mealplan_state

    @app.post("/api/calendar-check/run", status_code=202, dependencies=[Depends(require_auth)])
    async def calendar_check_run():
        if not calcheck_state["running"]:
            asyncio.create_task(run_calendar_check())
        return {"started": True}

    @app.get("/api/calendar-check", dependencies=[Depends(require_auth)])
    def calendar_check_status():
        return calcheck_state

    @app.get("/sw.js")
    def sw():  # served from root so its scope covers the whole app
        return FileResponse(STATIC / "sw.js", media_type="application/javascript")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def build() -> FastAPI:  # uvicorn entry point: uvicorn app.main:build --factory
    return create_app()
