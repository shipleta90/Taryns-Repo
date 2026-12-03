---
name: meal-plan
description: >-
  Plan the household's weeknight dinners for the coming week and generate a
  consolidated grocery list, published as a styled Artifact. Use this skill
  whenever the user invokes /meal-plan, asks "what's for dinner this week",
  asks for a meal plan or grocery/shopping list for the week, or when it
  fires automatically on the Friday meal-planning Routine. ALSO use when the
  user asks to swap out one night's dinner, regenerate the grocery list, or
  adjust the plan for a dietary request or upcoming event. Do NOT use for a
  single one-off recipe request, general nutrition or cooking advice, meal
  prep for lunches/breakfasts (this skill covers dinners only unless the
  user explicitly asks to expand scope), or restaurant recommendations.
---

# Meal Plan

Taryn's household needs a low-effort answer to "what's for dinner" each
week, not a recipe-browsing session. This skill exists so that every Friday
(and any time it's invoked mid-week) produces the same reliable output:
three easy, healthy-ish weeknight dinners — one of them hands-off in the
slow cooker, for the night nobody wants to stand at the stove — and one
shopping list that's actually usable at the store — merged, organized by
aisle, and free of things already in the pantry.

## Household (fixed context — don't re-ask)

2 adults, 2 adolescent boys, 1 toddler girl. Plan portions accordingly
(adolescent boys eat like adults or more; toddler needs a soft/mild version
of the same meal, not a separate dish). Unless the user says otherwise in
the conversation or a prior note, assume no standing allergies or diet
restriction — but always honor whatever the user states inline for that
run (e.g. "no red meat this week," "Jake's away Tuesday," "keep it dairy
light").

## Core rule

Every dinner must have: a protein, be fairly healthy (balanced, not fried
or ultra-processed as the main event), and be realistic for a weeknight —
roughly 30 minutes of active effort or less. If a plan doesn't clear that
bar, cut it before presenting it.

## Workflow

0. **Check Sunbasket first.** Sunbasket arrives on Mondays some weeks and
   covers **2 dinners**. Search Gmail (`from:sunbasket.com newer_than:10d`;
   Phillip forwards these to Taryn). Newest email decides: a shipped /
   on-its-way / order-confirmed email means a box is coming, so plan **2 fewer
   dinners** (keep the slow-cooker one) and leave their ingredients off the
   grocery list; a "skipped" email, or no Sunbasket email at all, means a
   normal week. Say which in the summary ("Sunbasket week: 1 dinner planned +
   2 Sunbasket nights").

1. **Determine the run mode.**
   - **Automated (Friday Routine) run**: the prompt says so explicitly, or
     there's no live back-and-forth possible. Skip all questions — proceed
     straight to generating the plan using the fixed household context,
     general pantry-staple assumptions (salt, oil, common spices, rice/pasta
     on hand), and nothing else. It still stops at step 2b for Taryn's
     approval: propose the dinners, end the turn, and finish the rest when
     she replies in that conversation.
   - **Interactive run**: the user is actively chatting. Ask **one**
     compact question covering both leftovers/pantry items already on hand
     and any requests for the week (dietary tweaks, a night to skip, an
     ingredient to use up) — don't split this into multiple questions, and
     don't ask again if they already answered it earlier in the
     conversation or gave the info unprompted.

2. **Pick three dinners, one of them a slow cooker recipe.** Rotate
   proteins across the week (don't repeat the same one twice) and vary
   cuisine/prep style so it doesn't feel repetitive week to week. Exactly
   one of the three should be built around the slow cooker — a
   dump-and-go recipe with under 15 minutes of hands-on time. **The
   slow-cooker dinner is always Sunday** (the Sunday right after the Friday
   plan, so the week starts with dinner already done and leftovers for
   Monday lunch). The other two
   follow the usual bar: sheet-pan, one-pot, or simple stovetop/oven meals,
   nothing with more than ~6 active steps. Note a toddler-friendly
   adjustment inline where a dish runs spicy, tough to chew, or otherwise
   isn't a straightforward serve (e.g. "set aside plain pasta + chicken for
   [toddler] before adding sauce").

2b. **Get Taryn's approval before anything else.** Show the three dinners
   (night, dish, protein, one-line description, toddler note, short
   ingredients and steps) as a **draft**: publish the page titled
   "Week of [Month Day] (draft)" with no grocery list, or list them in the
   reply. Add nothing to Todoist and build no grocery list yet. Open the
   reply with one line she can act on ("Dinners ready for your OK: Sun …,
   Mon …, Tue …") and end with: "Reply 'approved' to add these to the hub and
   build the grocery list, or tell me what to swap." If she asks for a swap,
   change only what she asked about and ask again. Steps 3–6 happen only
   after she approves ("approved", "looks good", "yes").

3. **Build the grocery list.** Consolidate ingredients across all three
   dinners into one list — merge duplicates (e.g. two dinners calling for
   an onion becomes one line, "2 onions"), and drop anything the user said
   they already have. Group by store section: Produce, Meat & Seafood,
   Dairy & Eggs, Pantry/Dry Goods, Frozen, Other. Skip a section header if
   it would be empty.

4. **Put it on the family hub (Todoist).** The kitchen hub reads dinners and
   groceries live from Todoist, so:
   - **Dinners:** add one task per dinner to the Todoist project **"Dinners"**
     with a due date (`due_string` like "Sunday"). **The slow-cooker dinner
     always goes on Sunday** (the one right after the Friday run).
     Normal weeks: slow cooker Sunday, the other two on Monday and Tuesday.
     Sunbasket weeks: slow cooker Sunday, plus "Sunbasket: (dish name if the
     email says, else 'Sunbasket meal')" on Monday and Tuesday.
     Don't duplicate a dinner already on that day.
   - **Groceries:** hand the consolidated list to the `grocery` skill, which
     adds to the Todoist "Groceries" project without duplicates.
   - If Todoist can't be reached, still publish the artifact and say clearly in
     the reply that the hub wasn't updated.

5. **Publish as an Artifact.** Load the `artifact-design` skill before
   writing the page — this is a real deliverable the household will look at
   on a phone in the kitchen or at the store, not a throwaway. Use the
   output format below as the content structure; let artifact-design guide
   the visual execution (typography, spacing, light/dark support). Give it
   a title like "Week of [Month Day]" so repeat weeks are distinguishable
   in the artifact gallery.

6. **Hand off.** After approval, republish the page without "(draft)" and
   with the grocery list, then reply with the artifact link and how many
   grocery items were added versus already on the list.

## Output format

Structure the artifact content as:

- **Header**: "Week of [date range]"
- **Three dinner cards**, one per night, each showing: night label (or
  "Night 1" if not date-bound; mark the slow-cooker one clearly:
  "Sunday · slow cooker"), dish name, the protein, a one-line description,
  and any toddler-adjustment note.
- **Grocery list**: grouped by store section as in step 3, each item as a
  checkable line (`- [ ] item — quantity`) so it works as a shopping
  checklist.

## Calibration

Three dinners, one of them slow-cooker, and dinner-only is the default
scope — don't expand to seven nights, lunches, or breakfasts unless the
user asks for that explicitly in the request. Conversely, don't shrink
below three (except a Sunbasket week: one planned dinner plus the two Sunbasket nights), don't drop the slow-cooker night, and don't skip the grocery
list even if the user only asked "what's for dinner" — the list is the
point of the skill, not an optional extra.

## Example

Interactive input: "/meal-plan, oh and we've got a ton of ground turkey in
the freezer already, use that on one night"

→ Ask once: "Got it, one night built around the ground turkey you've got.
Anything else already in the fridge/pantry I should plan around, or any
nights to skip?" Then propose three dinners — one of them a slow
cooker recipe, one featuring the turkey — as a draft and wait. After
"approved": consolidated list (turkey omitted), Todoist, final page, link
in reply.

Automated Friday firing (no user present): skip the pantry question,
propose the draft using household defaults, and end the turn waiting for
approval. When Taryn replies "approved", finish steps 3–6.
