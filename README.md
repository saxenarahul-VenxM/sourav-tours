# Sourav Tours & Travels – Enquiry Chatbot + Staff Dashboard (WIP 3, Learning Team 7)

Done: Step 1 (database, seed, fare and payment calculators), Step 2 (customer chat page),
Step 3 (staff inbox and case view), Step 4 (email on Send), Step 5 (ticket page),
Step 6 (auto-routing, reminders, after-hours queue), Step 7 (canned replies, summary, feedback).

## Run

```bash
pip install -r requirements.txt
streamlit run app.py   # chat /, staff /staff, case /case, summary /summary, ticket /ticket; creates data/sourav.db
python -m pytest -v    # all tests
python -m http.server 8080 -d website   # website at http://localhost:8080 (chat needs the app running)
```

AI is off by default (offline keyword mode). To switch it on, copy
`.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and fill in the provider details.
Each staff member logs in with their own passcode from `[staff.passcodes]` in the same file
(`"Name" = "passcode"`); a name without a passcode cannot log in.
Email stays off until the `[email]` section is filled (Gmail app password or Hotmail; both shown in the example).
Staff replies always go to the ticket page; they are emailed only after Send and only if the customer gave an email.

Database: SQLite (data/sourav.db) locally and in tests. Set `[database] url` (Supabase "Session pooler"
connection string) to use Postgres instead; core/pg.py turns the app's SQLite-style SQL into Postgres SQL.
Check a Postgres with `TEST_DATABASE_URL=<url> python -m pytest tests/test_postgres.py` (uses a throw-away schema).

## Going live (free)

GitHub (code) → Streamlit Community Cloud (app.py; paste secrets.toml text in Secrets) → Supabase (database)
→ GitHub Pages: the live website is https://saxenarahul-venxm.github.io/sourav-tours-site/ (served from the
public repo `sourav-tours-site`, branch `main`, folder `/`). That repo is a copy of this repo's `website/`
folder. Edit files in `website/` here, then copy the changed files to `sourav-tours-site` so the live site updates.
`CHAT_BASE` in website/chat.js is the Streamlit app address (on localhost it uses the local app).
AI: Groq works as `provider = "openai_compatible"`, `base_url = "https://api.groq.com/openai/v1"`.

## How a message is handled (core/bot.py)

1. Length (max 500) and rate limit (20 per 10 minutes) checks
2. If a case already exists: message is added to it, bot repeats the reference
3. Rules (core/rules.py): greeting, self-drive, then handoff triggers
4. Fare estimate (core/chat_fare.py, maths in core/fare.py); group size ("12 log ke liye") lists the vehicles
   that fit, also in front of a booking form
5. FAQ match (core/faq.py)
6. AI intent (core/ai.py), only if nothing above matched; for general questions the AI answers from the
   vehicles and FAQ tables only, or says UNKNOWN
7. Not understood twice: hand over to staff

Live updates: the staff case view, the customer chat (after a case exists) and the ticket page re-read
messages every 5 seconds, so replies show without a refresh.

A case (STS-0001) is created only after the form is sent with consent ticked and a mobile or email.

## Files

| Path | What it holds |
|---|---|
| app.py | customer chat page |
| core/schema.sql, core/db.py | 11 tables, connection (SQLite or Postgres), 60-day clean-up |
| core/pg.py | Postgres (Supabase) connection that behaves like SQLite |
| staff_ui.py | website look for the staff pages (sky, white cards) |
| core/seed.py | vehicles, FAQs, staff (from the business document) |
| core/fare.py, core/payments.py | fare maths and 20/20/60 schedule |
| core/rules.py | length, rate limit and handoff rules (plain Python) |
| core/faq.py, core/chat_fare.py | FAQ matching and fare replies |
| core/cases.py | saving conversations, messages, feedback and cases |
| core/ai.py | AI wrapper (swap provider here) |
| core/bot.py | message handling order |
| common.py | shared page start-up (settings, database, passcode check) |
| pages/staff.py | staff dashboard: login, KPIs, charts, inbox |
| pages/case.py | one case: conversation, reply, note, status, assign, quote, payments |
| core/staff.py | staff actions, each written to the activity log |
| core/mailer.py | SMTP email for staff replies (Gmail or Hotmail) |
| core/ticket.py, pages/ticket.py | ticket page: reference + mobile/email check, thread without internal notes, customer reply |
| core/routing.py | auto-routing to the active staff member with fewest open cases, 2 working-hour and 24-hour reminders, after-hours queue (routed from 9 AM) |
| core/reports.py, pages/summary.py | canned replies, summary metrics, feedback summary |
| website/ | public website (index.html, style.css); chat.js opens the chatbot (app.py?embed=true&widget=1) in a panel |
| website/distances.json | road km from Delhi + coordinates per place. "Get a quote" on the website and the chat bot both read it: base fare = km × rate (round trip = twice). Between two places other than Delhi the km is the straight line × 1.2, an estimate. The km are approximate: check and correct them here |
| tests/ | 117 tests (one runs only with TEST_DATABASE_URL) |

Business facts come only from `Sourav_Tours_and_Travels_Business_Document.docx`.
