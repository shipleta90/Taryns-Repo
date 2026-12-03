"""Bruce's Friday meal plan: he proposes next week's dinners as one card; nothing goes into
Todoist until Taryn approves it. Approving adds the dinners (Dinners project) and the merged
grocery list (Groceries project, by section, skipping what's already there)."""

NIGHTS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
SECTIONS = ["Produce", "Meat & Seafood", "Dairy & Eggs", "Bakery", "Pantry", "Frozen", "Household", "Other"]

# What the Friday job tells Bruce (as an app update in his chat).
FRIDAY_NOTE = """[App update: Friday meal plan. Plan next week's dinners and propose them with propose_meal_plan.
Household: 2 adults, Brooks (13) and Elliott (11), who eat like adults or more, and Pierce (1.5), who eats a soft, mild version of the same meal, not a separate dish.
- 3 dinners: Sunday is ALWAYS a slow-cooker dump-and-go recipe (under 15 minutes hands-on); Monday and Tuesday are sheet-pan, one-pot or simple stovetop/oven meals, about 30 minutes of active effort or less, no more than ~6 steps. Sunbasket covers Wednesday onward (added separately), so don't plan around it.
- Every dinner has a protein and is fairly healthy (not fried or ultra-processed). No repeated protein; vary cuisines.
- Toddler note on each dinner (e.g. "set aside plain chicken and pasta for Pierce before saucing"); "" if none is needed.
- Short ingredient list and numbered steps (as plain strings) for each dinner.
- Grocery list: merge ingredients across the 3 dinners, combine duplicates ("2 onions"), skip pantry staples (salt, pepper, oil, common spices, rice, pasta). Quantity after a dash only when it matters ("Chicken thighs — 2 lb"). One section each.
Then reply in one line that next week's dinners are ready for approval.]"""

SYSTEM_RULES = """
Weekly dinners:
- propose_meal_plan puts next week's dinners and the grocery list on one card. Nothing goes into Todoist until {owner} approves it.
- If {owner} asks to swap a dinner or change the plan, propose the whole updated plan again with propose_meal_plan (it replaces the earlier card). Change only what was asked.
"""

PUSH = {"title": "Bruce", "body": "Next week's dinners are ready for your OK.",
        "tag": "meal-plan", "url": "/?tab=chat"}


def clean_plan(a: dict) -> dict:
    """Validate the model's tool input into the card's payload."""
    dinners = []
    for d in a.get("dinners") or []:
        title = " ".join((d.get("title") or "").split())[:120]
        if not title:
            continue
        night = d.get("night") if d.get("night") in NIGHTS else ""
        if not night:
            raise ValueError("each dinner needs a night (Sunday ... Saturday)")
        dinners.append({
            "night": night, "title": title, "slow_cooker": bool(d.get("slow_cooker")),
            "protein": (d.get("protein") or "")[:60], "description": (d.get("description") or "")[:300],
            "toddler_note": (d.get("toddler_note") or "")[:300],
            "ingredients": [str(x)[:120] for x in (d.get("ingredients") or [])][:25],
            "steps": [str(x)[:400] for x in (d.get("steps") or [])][:12],
        })
    if not 1 <= len(dinners) <= 7:
        raise ValueError("propose between 1 and 7 dinners")
    if len({d["night"] for d in dinners}) != len(dinners):
        raise ValueError("two dinners are on the same night")
    groceries, seen = [], set()
    for g in a.get("groceries") or []:
        item = " ".join((g.get("item") or "").split())[:120]
        if not item or norm(item) in seen:
            continue
        seen.add(norm(item))
        groceries.append({"item": item, "section": g.get("section") if g.get("section") in SECTIONS else "Other"})
    dinners.sort(key=lambda d: NIGHTS.index(d["night"]))
    return {"dinners": dinners, "groceries": groceries}


def norm(item: str) -> str:
    """'Chicken thighs — 2 lb' and 'chicken thigh' are the same grocery."""
    name = item.split("—")[0].split(" - ")[0].strip().lower()
    name = " ".join(name.split())
    return name[:-1] if name.endswith("s") and not name.endswith("ss") else name


def dinner_task_title(d: dict) -> str:
    return ("Slow cooker: " if d["slow_cooker"] and not d["title"].lower().startswith("slow cooker")
            else "") + d["title"]


def apply(todoist, dinners_project: str, groceries_project: str, plan: dict) -> str:
    """Write an approved plan to Todoist. Returns a one-line result for the card."""
    if todoist is None:
        raise RuntimeError("Todoist isn't connected yet. On the Mac mini run: python -m app.secrets set-todoist-token")
    ids = todoist.project_ids([dinners_project, groceries_project])
    if dinners_project not in ids or groceries_project not in ids:
        raise RuntimeError(f"Todoist needs projects named {dinners_project!r} and {groceries_project!r}.")

    existing_dinners = {" ".join(t.get("content", "").split()).lower() for t in todoist.tasks(ids[dinners_project])}
    added_dinners = 0
    for d in plan["dinners"]:
        title = dinner_task_title(d)
        if title.lower() in existing_dinners:
            continue
        desc = d["description"] + (f"\n\nPierce: {d['toddler_note']}" if d["toddler_note"] else "")
        todoist.add(title, ids[dinners_project], due_string=d["night"], description=desc.strip())
        added_dinners += 1

    gid = ids[groceries_project]
    on_list = {norm(t.get("content", "")) for t in todoist.tasks(gid)}
    section_ids = {name.strip().lower(): sid for sid, name in todoist.sections(gid).items()}
    added, already = 0, 0
    for g in plan["groceries"]:
        if norm(g["item"]) in on_list:
            already += 1
            continue
        todoist.add(g["item"], gid, section_id=section_ids.get(g["section"].lower(), ""))
        on_list.add(norm(g["item"]))
        added += 1

    s = "" if added_dinners == 1 else "s"
    result = f"Added {added_dinners} dinner{s} to the hub and {added} grocery item{'' if added == 1 else 's'}"
    return result + (f" ({already} already on the list)." if already else ".")
