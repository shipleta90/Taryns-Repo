import time

import pytest
from fastapi.testclient import TestClient

from app import mealplan
from app.assistant import Assistant
from app.config import Settings
from app.db import Database
from app.main import create_app
from tests.fakes import FakeLLM
from tests.test_assistant import FakeCal, FakeClaude, FakeMail, text, tool
from tests.test_push import AUTH, SUB, pusher_for


def dinner(night, title, slow=False, toddler=""):
    return {"night": night, "title": title, "slow_cooker": slow, "protein": "chicken",
            "description": "Easy and good.", "toddler_note": toddler,
            "ingredients": ["2 lb chicken thighs"], "steps": ["Cook it."]}


PLAN = {
    "dinners": [dinner("Monday", "Sheet-pan salmon"),
                dinner("Sunday", "Beef ragù", slow=True, toddler="Shred his beef fine."),
                dinner("Tuesday", "Lemon chicken orzo")],
    "groceries": [{"item": "Chicken thighs — 2 lb", "section": "Meat & Seafood"},
                  {"item": "Butter", "section": "Dairy & Eggs"},
                  {"item": "butter", "section": "Dairy & Eggs"},
                  {"item": "Tomato paste", "section": "Pantry"},
                  {"item": "Lemons", "section": "Produce"}],
}


class Todo:
    """Todoist stand-in with a Dinners and a Groceries project."""

    def __init__(self):
        self.added = []
        self.data = {"p-din": [{"id": "d1", "content": "Sunbasket: noodles"}],
                     "p-gro": [{"id": "g1", "content": "Lemon"}]}

    def project_ids(self, names):
        ids = {"dinners": "p-din", "groceries": "p-gro", "family": "p-fam", "cece": "p-cece"}
        return {n: ids[n.lower()] for n in names if n.lower() in ids}

    def tasks(self, pid):
        return self.data.get(pid, [])

    def sections(self, pid):
        return {"s-meat": "Meat & Seafood", "s-dairy": "Dairy & Eggs", "s-pantry": "Pantry"}

    def add(self, content, project_id, labels=None, due_string="", section_id="", description=""):
        self.added.append({"content": content, "project": project_id, "due": due_string,
                           "section": section_id, "description": description})
        self.data.setdefault(project_id, []).append({"id": f"n{len(self.added)}", "content": content})
        return {"id": "new"}


def test_clean_plan_sorts_nights_and_merges_groceries():
    pl = mealplan.clean_plan(PLAN)
    assert [d["night"] for d in pl["dinners"]] == ["Sunday", "Monday", "Tuesday"]
    assert [g["item"] for g in pl["groceries"]] == ["Chicken thighs — 2 lb", "Butter", "Tomato paste", "Lemons"]


def test_clean_plan_rejects_bad_plans():
    with pytest.raises(ValueError):
        mealplan.clean_plan({"dinners": [], "groceries": []})
    with pytest.raises(ValueError):
        mealplan.clean_plan({"dinners": [dinner("Monday", "A"), dinner("Monday", "B")], "groceries": []})


def test_apply_adds_dinners_and_only_missing_groceries():
    todo = Todo()
    result = mealplan.apply(todo, "Dinners", "Groceries", mealplan.clean_plan(PLAN))
    dinners = [a for a in todo.added if a["project"] == "p-din"]
    assert [(d["content"], d["due"]) for d in dinners] == [
        ("Slow cooker: Beef ragù", "Sunday"), ("Sheet-pan salmon", "Monday"), ("Lemon chicken orzo", "Tuesday")]
    assert "Pierce: Shred his beef fine." in dinners[0]["description"]
    groceries = {a["content"]: a["section"] for a in todo.added if a["project"] == "p-gro"}
    assert groceries == {"Chicken thighs — 2 lb": "s-meat", "Butter": "s-dairy", "Tomato paste": "s-pantry"}
    assert result == "Added 3 dinners to the hub and 3 grocery items (1 already on the list)."
    # approving the same plan again adds nothing twice
    todo.added.clear()
    mealplan.apply(todo, "Dinners", "Groceries", mealplan.clean_plan(PLAN))
    assert todo.added == []


@pytest.fixture
def make(tmp_path):
    db = Database(tmp_path / "t.sqlite3")
    todo = Todo()
    s = Settings(token="t", dry_run=True, max_trash_per_run=1, lookback_hours=24, triage_at="", data_dir=tmp_path)

    def build(script):
        return Assistant(FakeClaude(script), db, lambda: FakeMail(), lambda: FakeCal(), s, lambda: todo)
    return build, db, todo


def test_nothing_is_added_until_approved_and_a_swap_replaces_the_card(make):
    build, db, todo = make
    a = build([tool("propose_meal_plan", PLAN), text("Next week's dinners are ready for approval.")])
    a.send("plan dinners")
    first = db.pending_proposals_of_kind("meal_plan")
    assert len(first) == 1 and todo.added == []

    swapped = {**PLAN, "dinners": [*PLAN["dinners"][:2], dinner("Tuesday", "Shrimp tacos")]}
    a = build([tool("propose_meal_plan", swapped), text("Swapped Tuesday.")])
    a.send("swap tuesday for shrimp")
    pending = db.pending_proposals_of_kind("meal_plan")
    assert len(pending) == 1 and pending[0]["id"] != first[0]["id"]
    assert db.get_proposal(first[0]["id"])["status"] == "rejected"
    assert todo.added == []

    done = a.approve(pending[0]["id"])
    assert done["status"] == "done" and done["result"].startswith("Added 3 dinners")
    assert ("Shrimp tacos", "Tuesday") in [(x["content"], x["due"]) for x in todo.added]


def test_friday_job_proposes_and_sends_push(tmp_path):
    db = Database(tmp_path / "agent.sqlite3")
    db.add_push_subscription(SUB["endpoint"], "pk", "ak")
    p, rec = pusher_for(db)
    s = Settings(token="secret", dry_run=True, max_trash_per_run=1, lookback_hours=24, triage_at="",
                 data_dir=tmp_path, briefing_at="", morning_at="", followup_check_minutes=0,
                 budget_sync_at="", meal_plan_at="")
    claude = FakeClaude([tool("propose_meal_plan", PLAN), text("Next week's dinners are ready for approval.")])
    with TestClient(create_app(s, db=db, gmail=FakeMail(), calendar=FakeCal(), llm=FakeLLM(), pusher=p,
                               claude=claude, todoist=Todo())) as c:
        assert c.post("/api/meal-plan/run", headers=AUTH).status_code == 202
        for _ in range(100):
            st = c.get("/api/meal-plan", headers=AUTH).json()
            if not st["running"] and (st["last"] or st["error"]):
                break
            time.sleep(0.05)
        assert st["error"] is None
        assert [m["body"] for _, m in rec.sent] == ["Next week's dinners are ready for your OK."]
        assert "Friday meal plan" in claude.calls[0][-1]["content"][-1]["text"]
        cards = [i for i in c.get("/api/chat", headers=AUTH).json()["items"] if i["type"] == "proposal"]
        assert cards[0]["kind"] == "meal_plan" and cards[0]["status"] == "pending"
