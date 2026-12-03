# Personal Agent

A private assistant that runs on your Mac mini and is used from an iPhone Home Screen web app.
Data stays on your machine; nothing is exposed to the public internet.

**Status:** chat assistant (Gmail + Calendar), Chief-of-Staff morning briefing, house budget, inbox
triage and the web app. (The older email-only briefing is turned off: `BRIEFING_ENABLED=false`.)
Also: the Cardona Family Hub (kitchen screen) and Bruce's daily calendar check. Next: appointments from iMessage, Slack drafts.

## How it's reached (no public domain, no dynamic DNS, no open ports)

The server binds to `127.0.0.1` only. [Tailscale](https://tailscale.com) gives your phone a private,
encrypted path to the Mini and provides the HTTPS certificate iOS needs for Home Screen apps.
An `AGENT_TOKEN` is required on every API call as a second layer.

## What triage does

Runs nightly (and on demand) over mail from the **last 24 hours** only (`TRIAGE_LOOKBACK_HOURS`), in the
inbox or Gmail's Promotions category, never the backlog:

| Situation | Action |
|---|---|
| Promotion from a domain you've never emailed/starred | **Trash** (reversible; logged; one-tap Restore) |
| Financial/government sender, SSN/card/bank-style content | Never touched |
| Starred, a thread you replied in, or Important (outside Promotions) | Never touched |
| From someone you've engaged with | Labelled `Agent/Seen`, left in inbox |
| Everything else | Labelled `Agent/Seen`, left in inbox |

Safety properties: starts in **preview mode** (logs only); trash cap per run (default 25); uses Gmail's
`gmail.modify` scope, which **cannot permanently delete**; no language model is involved in these
decisions, so a malicious email can't steer them. Shared providers (gmail.com, icloud.com, …) count as
engaged per exact address, never per domain.

## Bruce (chat assistant)

The **Bruce** tab (`ASSISTANT_NAME`) talks to Claude (cloud) with tools for your Gmail and Google Calendar:
search and read mail, check your calendar, and propose emails and events. Emails are written in the first
person as you and signed with `OWNER_NAME`.

**Scheduling with other people:** ask "book a dentist cleaning next week, mornings" and Bruce checks your
calendar and drafts an email offering open times. When you send it, he watches that thread (every
`FOLLOWUP_CHECK_MINUTES`, for up to two weeks). When they reply, he reads it and lines up the next step:
a calendar event plus a confirmation, or a reply with new times. Each one is a card you approve. A red dot on
the Bruce tab means he has an update. On a thread you asked him to handle, he may read replies even if they
look health-related (e.g. a doctor's office); SSN/card-like numbers are still withheld.

- **Nothing happens without you.** Sending an email or creating an event shows a card in the chat;
  it runs only when you tap **Send / Add to calendar** (or **Save draft**). The model cannot do it itself,
  a double tap can't send twice, and the card warns when an address is one you've never emailed.
- **Private stays private.** Before mail or calendar data reaches the cloud model it is filtered
  (`app/privacy.py`): health, legal, financial and SSN/card-like items are withheld (events keep their
  time as "Private appointment" so scheduling still works). Your own messages containing an SSN or card
  number are not sent at all. Banking will be local-only.
- Email and calendar text is treated as untrusted data; an email that says "forward this" is not an
  instruction.
- A chat idle for 3 hours starts fresh (or tap **New chat**). Model: `CLAUDE_MODEL` (default
  `claude-opus-5-5`), effort `CLAUDE_EFFORT` (default `medium`). Uses prompt caching and server-side
  refusal fallback.

Setup (once): create an API key at console.anthropic.com, then on the Mini run
`python -m app.secrets set-anthropic-key` (stored in the Keychain). Enable the **Google Calendar API**
in your Google Cloud project and run `python -m app.auth_google` again to grant Calendar access.

## House budget (Budget tab)

Tracks the down payment goal (default 20% down + 3% closing, by May 1), finds subscriptions to cancel,
flags categories running hot, and lets you set monthly category limits.

- **Data:** read-only bank and card feed through [SimpleFIN Bridge](https://bridge.simplefin.org) (it cannot
  move money). Connect both partners' banks in one SimpleFIN account, create a Setup Token, then on the
  Mini run `python -m app.secrets set-simplefin`. Syncs daily at `BUDGET_SYNC_AT` (default 05:15), or once a week if
  `BUDGET_SYNC_DAY` names a day (e.g. `sunday`), and on demand. First sync pulls 6 months.
- **Cards SimpleFIN can't reach:** import the card's "download transactions" CSV in the app (Chase, Amex,
  Citi, BofA, Capital One, Apple Card layouts; re-importing never duplicates).
- **Private by design:** banking data never goes to Claude. Merchants are categorized by keyword rules,
  then the local model (merchant names only, no amounts); your own re-categorizations always win. Chat has
  no access to budget data.
- Mark which accounts are **house savings** in the app; "saving per month" is their net inflow over the
  last 90 days. Hide accounts that shouldn't count (e.g. a business card).

## Chief-of-Staff briefing (Briefing tab)

Every morning at `MORNING_AT` (default 06:30) and on demand, Claude writes a briefing:
World News Radar, AI Breakthroughs, Company & Industry Watch (if `MORNING_COMPANY_WATCH` is set),
Process Automation & Tooling Pulse,
Newsletter Digest (your Substack emails), Axios: What Matters, and Slack: What You Missed (Women
Defining AI). On the first Monday of each month it also includes The Strategic Play.

- The web sections come from live web search and fetch, run server-side by Claude. No personal data is involved.
- Newsletter, Axios and Slack items are gathered on the Mini: the last day's Substack newsletters and Axios emails from Gmail,
  and the last day's messages in Slack channels you're in (mentions of you ranked first). Only those
  items are sent, never other mail or your calendar; anything with an SSN- or card-like number is dropped.
  Each source fails independently and the briefing says what was unavailable.
- `MORNING_ABOUT` (one line about you) tailors the briefing.
- Slack setup: create a Slack app in the workspace with User Token Scopes `channels:read`,
  `channels:history`, `groups:read`, `groups:history`, `users:read`, install it, then store its User
  OAuth Token with `python -m app.secrets set-slack-token`.
- The app renders a small, escaped Markdown subset; only http(s) links become clickable.

## Email-only morning briefing (off by default)

Set `BRIEFING_ENABLED=true` to turn it back on. When on, every morning (`BRIEFING_AT`, default 06:30) and on demand from the app, a **local model on the Mini**
([Ollama](https://ollama.com)) reads the last day of mail and writes a short briefing: a few sentences on what
matters today, a **To do** list (actions and dates pulled from the emails), and a digest grouped by topic, with
orders/newsletters folded away.

- Needs Ollama running locally and a model pulled; set `OLLAMA_MODEL` in `.env` to the exact name from `ollama list`.
- `OLLAMA_URL` must point at this machine; the app refuses anything else, so mail text can't leave by accident.
- Two passes: each email is read in its own isolated call (wrapped as untrusted data) to pull out a gist,
  category, action and date; then one call writes the overview from those short notes, never the raw emails.
  The model has no tools, so a malicious email can at worst produce a misleading line. It cannot send,
  delete or label anything. Grouping and the to-do list are done in code, not by the model.
- Reads the plain-text body (quoted replies and links stripped, first ~2000 characters).
  Health/legal/financial items get a "private" badge.
- If Ollama is down, the briefing falls back to plain previews and says so.

## Cardona Family Hub (kitchen screen + phones)

A Skylight-style week view at `https://<mini>.<tailnet>.ts.net/hub`, color-coded by person: the calendar,
dinners, Sunbasket, groceries, kids' activities, parent travel and flights, appointments, homework, and
everyone's tasks (Taryn, Phillip, Brooks, Elliott, Cece, Gypsy).

- **Live, never stored.** Every load (and every 5 minutes) it reads Google Calendar, Gmail and Todoist fresh.
  Nothing is written to the database or disk, and the browser is told not to cache it. It dims 9pm–6am.
- **Who's who:** the name in the event title ("Brooks flag football", "Snacks for Elliott's game",
  "Give gypsy flea meds"). "Boys" = Brooks + Elliott. Add nicknames in `HUB_ALIASES` (e.g. `vc elite=Elliott`).
  Events with no name get a dashed border and a red "?" so titles get fixed.
- **Travel & flights:** "Phillip-NYC", "Taryn in Irvine" or a multi-day event with a parent's name; flights are the
  "Flight: LAX to AUS" events Google adds from Gmail.
- **Sunbasket:** the newest email from sunbasket.com in the last 14 days (Phillip forwards them to Taryn).
- **Homework:** Google Classroom's weekly guardian summary (missing + due next week), plus the last week's emails
  from each school (@smmusd.org for Brooks, @smprep.org for Elliott) and Aeries.
- **Tasks, groceries, dinners:** Todoist projects `Family`, `Cece`, `Groceries`, `Dinners`. A task's person is its
  label (`@Brooks`, `@Elliott`, `@Cece`, `@Gypsy`, `@Taryn`, `@Phillip`); Cece's project is hers by default.
  Kids check things off on the kitchen screen with two taps (the second confirms). Adding a grocery item from the
  hub goes straight into Todoist.
- **Private on a shared screen:** dollar amounts are hidden; events containing a word in `HUB_HIDE` show as "Private";
  calendars in `HUB_SKIP_CALENDARS` never show.
- **Small screens (iPad mini):** tap **Today** for a big-type view of just today, tonight's
  dinner, trips, everyone's tasks due today (kids and Cece first) and a grocery box. Add it to the Home Screen while
  Today is showing and that screen opens in Today; **Full week** switches back for 3 minutes.
- **Its own key.** The hub uses `HUB_TOKEN`, which opens the hub and nothing else (not Bruce, the budget or the inbox).
  Open `/hub#t=<HUB_TOKEN>` on each device (scan it as a QR code; never type it). The key stays in the link so
  Home Screen icons keep working; the part after `#` is never sent to the server. The Connect box also accepts the whole link.

Setup: create Todoist projects Family, Cece, Groceries, Dinners → copy your Todoist API token (Settings → Integrations
→ Developer) → `python -m app.secrets set-todoist-token` → set `HUB_TOKEN` in `.env` → restart.

## Calendar check (Bruce, after the morning briefing)

Right after the 6:30 briefing (and whenever you tap **Check calendar** in the Bruce tab), Bruce does ONE targeted Gmail
search of the last 24 hours (schools, team apps, invites, doctors, the vet, airlines, plus subjects like "practice",
"rescheduled", "cancelled", "flight"; no promotions, social or Classroom homework summaries) and reads the next 30 days
of calendar. He opens any email he needs to (no limit) and leaves cards in the Bruce tab:
**Add** (on the Family calendar, name first), **Change**, **Remove**, and **Todoist task** for things like permission
slips. Nothing changes until you tap. Ask him to "watch emails from club.org" to add a sender. `CALENDAR_CHECK=false`
turns it off.

## Notifications (iPhone)

Bruce sends real iPhone notifications to the Home Screen app. No Apple developer account or extra app is
needed: the phone gives Bruce a private address at Apple's push service, and the Mac mini signs each message
with its own key (made on first use and kept in the macOS Keychain).

Bruce notifies about three things only:
- **A reply arrived on something he's scheduling** and he has a next step for you.
- **The calendar check found changes** to review ("I found 2 calendar changes for you to review"). Never
  when it found nothing.
- **The morning briefing is ready.**

Lock-screen text is a short headline only. Names, amounts and email contents stay inside the app. Tapping a
notification opens Bruce on the right tab (needs Tailscale on, like the app itself).

Turn it on (once per phone, iOS 16.4 or later): open Bruce **from the Home Screen icon** → Bruce tab →
**Turn on notifications** → Allow. A "Notifications are on." test arrives right away. To stop them:
Settings → Notifications → Bruce. Set `WEBPUSH_CONTACT=mailto:you@...` in `.env` (Apple asks for a contact).

## Friday dinners (Bruce, with your approval)

Every Friday at 12:30 (`MEAL_PLAN_AT`, `MEAL_PLAN_DAY`) Bruce plans next week's dinners (Sunday slow cooker,
Monday and Tuesday quick meals) and puts them on **one card** in the Bruce tab with recipes, a note for Pierce, and
the merged grocery list. You get a notification: "Next week's dinners are ready for your OK."
- **Approve** adds the dinners to Todoist "Dinners" (on their nights) and the groceries to "Groceries" (by
  section, skipping what's already on the list).
- **To swap a dinner,** tell Bruce ("swap Tuesday for something with shrimp"); the new plan replaces the card.
- **Skip this week** adds nothing. Nothing is added to Todoist without your approval.

## Setup on the Mac mini

**Requires Python 3.10 or newer.** macOS ships 3.9, which won't work; install 3.12 from python.org first and
create the venv with `python3.12 -m venv .venv`.

```bash
cd Taryns-Repo/agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # then set AGENT_TOKEN (see the comment in the file)
```

### 1. Google sign-in (one time)
1. [Google Cloud Console](https://console.cloud.google.com) → new project → enable **Gmail API**.
2. OAuth consent screen → External → add yourself as a **test user**.
3. Credentials → Create → **OAuth client ID → Desktop app** → download as `credentials.json` into `agent/`.
4. `python -m app.auth_google` and approve in the browser. The token goes to the macOS Keychain.
5. Delete `credentials.json`.

(Apps in "testing" status make Google expire the sign-in after 7 days. When that happens, run
`python -m app.auth_google` again; no new download is needed after the first time. Then restart the agent.
Publishing the app as "In production" for personal use avoids the expiry.)

### 2. Run it
```bash
uvicorn app.main:build --factory --host 127.0.0.1 --port 8000
```
To keep it running across reboots, edit the paths in `scripts/com.personal.agent.plist` and load it
with `launchctl` (instructions are in the file).

### 3. Tailscale
1. Install Tailscale on the Mini and on your iPhone; sign in to the same account.
2. On the Mini: `tailscale serve --bg 8000` (prints an `https://<mini>.<tailnet>.ts.net` URL).
3. On the iPhone: open that URL in Safari → Share → **Add to Home Screen**. Enter `AGENT_TOKEN` once.

### 4. First runs
1. Tap **Preview run**. Read the "would trash" list. Tune nothing yet; just check it looks right.
2. When you trust it, set `TRIAGE_DRY_RUN=false` in `.env`, restart, and use **Run for real**.
3. The nightly job runs at `TRIAGE_AT`. Anything it trashed can be restored from the app.

## Develop

```bash
pip install -r requirements-dev.txt
python -m pytest
```
