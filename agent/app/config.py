"""Settings, read from the environment (a .env file is loaded if present)."""
import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    token: str
    dry_run: bool
    max_trash_per_run: int
    lookback_hours: int
    triage_at: str
    data_dir: Path
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.1:8b"
    briefing_enabled: bool = False   # turned off in the app; set BRIEFING_ENABLED=true to bring it back
    briefing_at: str = "06:30"
    briefing_max_items: int = 25
    morning_at: str = "06:30"        # Chief-of-Staff briefing time; "" turns it off
    morning_effort: str = "medium"
    morning_about: str = ""          # one line about you, to tailor the briefing
    morning_company: str = ""        # companies/industry for the "Company & Industry Watch" section
    budget_sync_at: str = "05:15"     # bank sync time; "" turns it off
    budget_sync_day: str = ""         # e.g. "sunday" to sync once a week; "" = every day
    timezone: str = "America/Los_Angeles"
    owner_name: str = "Taryn"            # emails are written and signed as this person
    assistant_name: str = "Bruce"
    followup_check_minutes: int = 10     # how often scheduling threads are checked for replies
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "medium"
    # Family hub (kitchen screen + phones). HUB_TOKEN only opens the hub, never Bruce/budget/inbox.
    hub_token: str = ""
    hub_aliases: str = ""                # e.g. "vc elite=Elliott; boys=Brooks+Elliott"
    hub_hide: str | None = None          # words that make an event "Private" on the hub; None = built-in list
    hub_skip_calendars: str = ""         # calendar names never shown on the hub, comma-separated
    todoist_projects: str = "Family,Cece,Groceries,Dinners"
    family_calendar: str = "Family"      # where Bruce adds family events
    calendar_check: bool = True          # Bruce's 6:30 calendar check (cards in the Bruce tab)
    meal_plan_at: str = "12:30"           # Bruce proposes next week's dinners; "" turns it off
    meal_plan_day: str = "friday"
    webpush_contact: str = ""            # "mailto:you@example.com" sent to Apple with each notification

    @property
    def db_path(self) -> Path:
        return self.data_dir / "agent.sqlite3"


def load_settings() -> Settings:
    _load_dotenv(Path(".env"))
    data_dir = Path(os.environ.get("AGENT_DATA_DIR", "./data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        token=os.environ.get("AGENT_TOKEN", ""),
        # Default to dry run: a misconfigured install must never delete anything.
        dry_run=_bool(os.environ.get("TRIAGE_DRY_RUN", "true")),
        max_trash_per_run=int(os.environ.get("TRIAGE_MAX_TRASH_PER_RUN", "25")),
        # Only mail from the last N hours is triaged (exact window, not calendar days).
        lookback_hours=int(os.environ.get("TRIAGE_LOOKBACK_HOURS", "24")),
        triage_at=os.environ.get("TRIAGE_AT", "02:30"),
        data_dir=data_dir,
        ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
        ollama_model=os.environ.get("OLLAMA_MODEL", "llama3.1:8b"),
        briefing_enabled=_bool(os.environ.get("BRIEFING_ENABLED", "false")),
        briefing_at=os.environ.get("BRIEFING_AT", "06:30"),
        briefing_max_items=int(os.environ.get("BRIEFING_MAX_ITEMS", "25")),
        morning_at=os.environ.get("MORNING_AT", "06:30"),
        morning_effort=os.environ.get("MORNING_EFFORT", "medium"),
        morning_about=os.environ.get("MORNING_ABOUT", ""),
        morning_company=os.environ.get("MORNING_COMPANY_WATCH", ""),
        budget_sync_at=os.environ.get("BUDGET_SYNC_AT", "05:15"),
        budget_sync_day=os.environ.get("BUDGET_SYNC_DAY", ""),
        timezone=os.environ.get("TIMEZONE", "America/Los_Angeles"),
        owner_name=os.environ.get("OWNER_NAME", "Taryn"),
        assistant_name=os.environ.get("ASSISTANT_NAME", "Bruce"),
        followup_check_minutes=int(os.environ.get("FOLLOWUP_CHECK_MINUTES", "10")),
        claude_model=os.environ.get("CLAUDE_MODEL", "claude-opus-5-5"),
        claude_effort=os.environ.get("CLAUDE_EFFORT", "medium"),
        hub_token=os.environ.get("HUB_TOKEN", ""),
        hub_aliases=os.environ.get("HUB_ALIASES", ""),
        hub_hide=os.environ.get("HUB_HIDE"),        # unset = built-in adult list (see hub.DEFAULT_HIDE)
        hub_skip_calendars=os.environ.get("HUB_SKIP_CALENDARS", ""),
        todoist_projects=os.environ.get("TODOIST_PROJECTS", "Family,Cece,Groceries,Dinners"),
        family_calendar=os.environ.get("FAMILY_CALENDAR", "Family"),
        calendar_check=_bool(os.environ.get("CALENDAR_CHECK", "true")),
        meal_plan_at=os.environ.get("MEAL_PLAN_AT", "12:30"),
        meal_plan_day=os.environ.get("MEAL_PLAN_DAY", "friday"),
        webpush_contact=os.environ.get("WEBPUSH_CONTACT", ""),
    )
