# Sponsorship Command Center

[![Open the live app](https://img.shields.io/badge/Open_the_live_app-0055FF?style=for-the-badge)](https://risa-sponsorship-command-center.onrender.com) [![Chat with the AI analyst](https://img.shields.io/badge/Chat_with_the_AI_analyst-0B1324?style=for-the-badge)](https://risa-sponsorship-command-center.onrender.com/#chat)

A working product for Challenge B (maximise sponsorship cash collected before the festival):

- an **analytics dashboard** on the real sponsor dataset;
- a **campaign and task manager** whose edits are saved and flow straight into the analytics;
- an **embedded AI analyst** (Claude) that answers from the live data through tools, diagnoses, recommends, proposes tasks for you to confirm, and says when the data cannot answer.

## Run it

Needs Python 3.10 or newer.

```bash
cd product
cp env.example .env           # then paste your free Gemini API key into .env
./run.sh                      # opens on http://localhost:8000
```

The first run creates `.venv`, installs `requirements.txt`, and imports `data/sponsor_dataset_original.xlsx` into `data/risa.db`. The dashboard, pipeline, bets, tasks and data views work without a key. Only the AI analyst needs a key: a free `GEMINI_API_KEY` from Google AI Studio (or, optionally, a paid `ANTHROPIC_API_KEY` for Claude).

**Free deployment** (all free plans, no card): GitHub hosts the code; Render runs it from `render.yaml` (Blueprint); Supabase Storage keeps a copy of the database. Render's free disk is wiped when the app sleeps, so with `SUPABASE_URL` and `SUPABASE_SECRET_KEY` set, the app restores its database on start and uploads a fresh copy a few seconds after every change. The Data tab shows the save status. On the free plan the app sleeps after about 15 minutes idle, so the first visit takes about a minute.

## What each part does

| Area | What you can do | How it stays honest |
|---|---|---|
| **As-of date** (top bar) | View the data as it stood on any day from 15 Jan to 20 Apr 2025. The default is 11 Apr, the day before the festival. | A date means the end of that day. Every table is filtered to records at or before that moment, so nothing later leaks in. Histories use the latest version as of that moment. |
| **Plan & projection** | The plan model (the strategy workbook's logic) with every input editable and labelled **Dataset / External / Assumption / Dataset + judgement / Plan target**, next to the live observed value where one exists. Outputs: funnel, signed value, deposit and balance cash, expected cash vs target. The projection shows where the live pipeline lands by the festival, with the open deals carrying the most expected value. A sensitivity ranking (the workbook method: ±10 points on probabilities, ±20% on the rest) shows which inputs move cash most, and matches the ranking on slide 3. Dataset targets are editable. | Reproduces the workbook exactly: 20.9 / 33.4 deals, ₹17.46L / ₹30.91L signed, ₹11.29L / ₹23.78L cash. Target edits are added as a new version at the as-of moment, so earlier views keep their targets. |
| **Overview** | Cash card, confirmed deals vs target, signed value, open pipeline and stale deals. A warm-vs-cold funnel and a weekly chart. The seven decision signals with scale / change / stop status. Lists of stalled warm brands, stale deals and duplicate outreach, with one-click "+ Task". **Targets vs actuals vs projection** (qualified brands, confirmed deals, signed value, cash). **What moved**: the last 7 days vs the 7 before, split warm / cold. | Cash shows **Unknown** because the dataset has no payment records, and signed value is never counted as cash. In-kind value is shown separately. "No data" is shown when the records needed for a signal don't exist. |
| **Pipeline** | Filter the opportunities. Change a stage or proposed value, then save. **Add a new opportunity** for an existing or new brand, or **log outreach or a response** (outreach, reply, meeting, introduction). Add a task per deal. | An edit adds a new version stamped at the current as-of moment. The dataset history is never overwritten, and earlier as-of views are unchanged. |
| **Bets & budget** | Five ranked bets with editable status, owner, budget and spend. The shared tooling budget (~₹11.3K) is a separate line. Each bet has a live KPI from the data and task progress. | Budget means incremental spend. Cash at stake (from the deck's bridge) is shown separately and is not spend. |
| **Tasks** | Board with To do / Doing / Done. Create, move, rename and delete tasks, each linked to a bet, brand or opportunity. | Tasks proposed by the AI appear only after you click **Add to tasks**, and are tagged "AI · confirmed". |
| **Campaigns** | **Create campaigns** (for example the capped cold test or the referral ask) and edit status, owner, budget, spend and signed-deal target. Each campaign shows its funnel, cost per signed deal, biggest drop-off stage and a **health flag** (scale / change / stop / no data) with its reason. | Each brand is counted once, by its first touch. Campaign association is labelled observational. The dataset has no campaign budgets, so cost figures appear once spend is entered. Rows created in the app survive a dataset re-import. |
| **Data & payments** | Upload a changed `.xlsx`, reset to the original, run a **Full reset** (clean slate: removes everything added in the app), record real payments, generate or clear **simulated** payments, and read the activity log. | Duplicate source rows are removed on import (3 interaction rows, 2 history rows and 1 qualification row in the original). A bad workbook is rejected with the missing sheet or column named. Simulated payments are labelled SIMULATED everywhere, with a banner. |

## The AI analyst

- **Grounding:** the model has no hardcoded answers. It calls tools that read the current database:
  - `get_overview`, `list_opportunities`, `get_campaign_performance` (with health, budget and drop-off), `get_bets_and_tasks`, `get_plan_model`, `get_projection` and `get_recent_changes`;
  - a read-only `run_sql` for unfamiliar questions (SELECT only, one statement, a 200-row cap, and an authorizer that blocks writes and the chat tables);
  - `calculate` for exact arithmetic.
  
  The panel shows which data sources each answer used, including the SQL.
- **Evidence vs assumption:** `get_plan_model` returns every plan input with its evidence label and the observed value. The model is told to name the label whenever it uses a number. It can also run a **what-if** (override any input without saving) and compare the results.
- **Projections and trends:** `get_projection` gives where the pipeline lands, the gap to target and targets vs actuals. `get_recent_changes` compares the last N days with the N before.
- **Diagnose and recommend:** the system prompt carries the dataset rules (separate populations, latest-version histories, value is not cash, no causal claims) and the team's decision thresholds.
- **Insight to task, with confirmation:** `propose_task` only creates a proposal card. You confirm or dismiss it, and on the next turn the model is told which you chose.
- **Admits limits:** if a question needs data that doesn't exist (payments, referral asks, contract terms), the model is told to say so and offer the closest question the data can answer.
- **Follow-ups:** the conversation is stored server-side per session, append-only, so the model keeps context across questions.
- **Changed data:** every answer is computed at question time, so uploads, edits and the as-of date change the answers.
- **Model (free):** Google Gemini via Google AI Studio's free tier.
  - The main model is `gemini-3.5-flash-lite`, at low thinking. It answered the demo questions accurately in 2–5 seconds.
  - Larger free models (`gemini-4-hydrogen`, `gemini-3.8-flash`) timed out under free-tier load in testing.
  - If a model's free per-minute quota runs out (429) or it is overloaded (503/504), the app moves on to the next free model: `gemini-3.1-flash-lite`, then `gemini-3.6-flash`, then `gemini-4-hydrogen`. Set the order with `RISA_GEMINI_MODELS`.
  - The SDK's long automatic retries are turned off, so an answer never hangs.
  - The full model response is kept in the history, as Google requires for multi-turn tool use.
  - Google may use free-tier conversations to improve its products. The data is synthetic; don't type personal details.
- **Model (optional, paid):** set `ANTHROPIC_API_KEY` (and `RISA_AI_PROVIDER=claude`) to use `claude-opus-5-5`.
  - It runs at medium effort with adaptive thinking, server-side refusal fallback (`fallbacks: "default"`) and a prompt-cached system prompt.
  - Server-side refusal fallback is on (`fallbacks: "default"`).
  - The system prompt is prompt-cached.
  - Set `RISA_MODEL` to use another model.

### Demo workflow (one complete loop, about 5 minutes)

1. **Measure.** Open **Overview** as of 11 Apr 2025:
   - Cash collected reads **Unknown**, because the dataset has no payment records.
   - Confirmed deals are 24 against a target of 28.
   - The decision signals show *Days in negotiation* at **Stop**, and the cold channel at **Stop**.
2. **Diagnose.** Ask the analyst: *"Why are we behind on confirmed deals, and which campaign should we stop?"* It should:
   - pull campaign performance;
   - show the cold campaigns with 0 signed from 33 opportunities, mostly stuck past 21 days, while the warm campaigns sign 24 of 25;
   - point to the 12 warm brands that met but never got a proposal;
   - say that the channel link is an association, not proof of cause.
3. **Follow up.** Ask: *"If we fixed that, would we reach ₹11.3L? What's evidence and what's assumption?"* It should:
   - use the projection and the plan model;
   - name which rates are dataset facts (for example warm proposal-to-signed, 24 of 25) and which are assumptions (payment behaviour);
   - run a what-if.
4. **Act.** Ask: *"Make tasks to send the standard offer to the three most recent stalled warm brands."* It proposes task cards. Click **Add to tasks**: they appear on the **Tasks** board tagged "AI · confirmed", and the bet's task count updates.
5. **Change the data.** On **Campaigns**:
   - set *Brand Discovery Email* to **stopped**;
   - create *Capped cold test (40 brands)*.
   
   On **Pipeline**, add an opportunity for one of the stalled warm brands at *proposal sent*. The overview funnel, the projection and the targets update straight away. Ask the analyst *"What changed?"* and it reads the new data.
6. **Admit limits.** Ask: *"What is our deposit on-time rate?"* or *"How many attendees came because of sponsor activations?"* It should say the data can't answer, and name what is missing (payment records; attendee-level data).

### Questions to try

- Why did cold outreach sign nothing? Is it just timing?
- Which deals should I chase this week, and why?
- How much cash have we collected? (Answers: unknown, since there are no payment records.)
- Compare Creator Network Referrals with Brand Discovery Email on cost of effort per signed deal.
- Which warm brands had a meeting but never got a proposal? Make tasks for the top three.
- What was our confirmed-deal count on 15 March, and what was the target then?
- What's the attendee conversion rate? (Answers: not in this dataset.)

## How the numbers are computed

| Number | Definition |
|---|---|
| Opportunity state | Latest `opp_history` version at or before the as-of moment, ordered by `effective_at` then insertion order. |
| Signed | Latest stage is `partner_confirmed`. Signed value counts **cash** deals only; in-kind is a separate memo. |
| Brand channel | The campaign of the brand's first interaction (first touch). Warm means Warm Partner Introductions, Partner Interest Form and Creator Network Referrals. |
| Proposal reached | Any version at `proposal_sent`, `negotiating` or `partner_confirmed`. |
| Stale | An open deal 14+ days in the same stage (change). Over 21 days means stop, which moves it to nurture. |
| Stalled warm brand | Warm first touch, meeting held, no opportunity. |
| Cash | Sum of payment records paid by the as-of moment. With no real records the cash status is **unknown**; simulated rows count only when the toggle is on. |

Checks against the analysis:
- Original data as of 11 Apr: 180 brands, 58 opportunities and 24 signed (20 cash, ₹20.0L; 4 in-kind, ₹2.4L).
- Warm: 24 of 25 opportunities signed. Cold: 0 of 33.
- 12 stalled warm brands and 5 duplicate-outreach brands.
- As of 15 Mar: 51 opportunities and 17 signed.

## Files

- `app/db.py`: workbook import (dedup by stable ID) and the SQLite schema.
- `app/metrics.py`: all analytics and signals, campaign health, week-over-week change, and the simulated-payment generator.
- `app/plan.py`: the plan model (workbook logic), sensitivity, in-season projection, and targets vs actuals.
- `app/chat.py`: the Claude tool loop, the tools and session storage.
- `app/main.py`: the API.
- `static/`: the UI (plain HTML, CSS and JS; SVG charts; Geist font served locally).
- `data/sponsor_dataset_original.xlsx`: an unmodified copy of the assignment dataset.

## How the chatbot was tested

It was tested live on Gemini's free tier (29 Nov 2026), in one conversation:
- **Diagnosis:** "why are we behind and which campaign to stop" gave all three cold campaigns 0 signed and said stop, with the numbers.
- **Evidence vs assumption:** on reaching ₹11.3L, it labelled signed value and channel results as dataset facts, and the collection fraction and payment probabilities as assumptions.
- **Insight to task:** it proposed three tasks for the most recent stalled warm brands; after confirmation, "did those get created?" listed them.
- **Changed data:** after stopping a campaign, adding a confirmed deal and a task, it reported all three edits and recomputed 25 of 28 deals.
- **Missing data:** it said the deposit on-time rate and the attendees caused by activations cannot be answered from the data.
- **Calculation:** Brand Discovery Email used 223 of 321 outreach attempts (69.5%), and cost per signed deal is undefined because it signed 0 deals.
- **What-if and follow-up:** if only 40% accept paying the balance before the festival, base cash drops by about ₹1.2L; the follow-up "and in the stretch plan?" gave about ₹4.2L.

Earlier, the tool loop, history storage and task confirmation were also tested with a stand-in for the API.

## Limitations

- **Cash:** the dataset has no payments, so real cash stays unknown until payments are recorded in the app. Simulated payments exist only for demonstration.
- **Referral rate:** asks are not recorded, so "intros per ask" shows no data.
- **Campaign budgets:** the dataset has no campaign spend, so cost per signed deal shows only after spend is entered in the app.
- **Projection:** deals still open are discounted by the plan's conversion inputs. The cold rate of 3% is an assumption, because the dataset has 0 cold wins.
- **No logins:** the app has a single shared workspace with no accounts. Anyone with the URL can edit. Every change is in the activity log, and **Full reset** on the Data & payments tab restores the original state in one click.
- **Free AI tier:** rate limits apply, and the free model may be a weaker analyst than a paid model.
- **Free hosting:** sleeps when idle (about a minute to wake up). A free Supabase project pauses after a week without activity, so open the app at least weekly until review.
