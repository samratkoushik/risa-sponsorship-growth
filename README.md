# RISA Labs Growth APM assignment: Challenge B, sponsorship cash

[![Open the live app](https://img.shields.io/badge/Open_the_live_app-0055FF?style=for-the-badge)](https://risa-sponsorship-command-center.onrender.com)
[![Chat with the AI analyst](https://img.shields.io/badge/Chat_with_the_AI_analyst-0B1324?style=for-the-badge)](https://risa-sponsorship-command-center.onrender.com/#chat)
[![Read the 3-slide deck](https://img.shields.io/badge/Read_the_3--slide_deck-4A5468?style=for-the-badge)](deck/Samrat_Koushik_Shaw_RISA_Growth_APM_Slides.pdf)

**Live app:** https://risa-sponsorship-command-center.onrender.com (dashboard, campaign and task manager, AI analyst). It works on phones too. It runs on free hosting, so **the first visit can take about a minute** while it wakes up.

**Try it in 2 minutes.** Open the chat link and ask:
1. "Why are we behind on confirmed deals, and which campaign should we stop?"
2. "Will we hit the ₹11.3L cash target? What is evidence and what is assumption?"
3. "What is our deposit on-time rate?" It should say the data cannot answer, because there are no payment records.
4. "Make a task to chase our longest-stuck negotiation." A task card appears, and nothing is created until you click **Add to tasks**.

**Author:** Samrat Koushik Shaw (Dual Degree), IIT Kharagpur. Applying for Associate Product Manager, Growth.

**Challenge:** B, sponsorship growth. The goal is to maximise sponsorship **cash collected before the festival**, for a major college festival in a Tier 1 Indian city. The city is left generic on purpose. Any Tier 1 city offers dense brand and media decision-makers, a large student base and easy in-person access, and nothing in the model depends on which city it is.

This README holds the detail that does not fit on three slides. It covers sources, assumptions, calculations, evidence labels, open gaps and how to rebuild everything.

---

## 1. Deliverables in this repository

| Item | What it is |
|---|---|
| **Live product** | Link on slide 1 of the deck (added at deployment). Free hosting, so the first visit after a quiet spell takes about a minute to wake up. |
| `deck/Samrat_Koushik_Shaw_RISA_Growth_APM_Slides.pdf` | The 3-slide strategy deck (16:9) |
| `RISA_Sponsorship_Model_v3.xlsx` | The funnel and cash model: live formulas, a Checks sheet, sensitivity |
| `product/` | The working product: analytics dashboard, campaign and task manager, and the embedded AI analyst. Setup, features, chatbot design, test results and a 6-step demo workflow are in **[product/README.md](product/README.md)** |
| `product/data/sponsor_dataset_original.xlsx` | The assignment's Sponsor Dataset, unmodified, kept for chatbot testing (the app can reset to it at any time) |
| `render.yaml` | One-click deployment settings for Render (free plan) |

---

## 2. Evidence labels used everywhere

Every number is tagged with one of three labels. The same legend appears on the slides.

| Label | Meaning |
|---|---|
| **Dataset** | Observed in `Sponsor Dataset.xlsx` after cleaning. The dataset is **synthetic** (CampusFest 2025, 12–13 Apr 2025, history 15 Jan–20 Apr 2025) and **observational**. It shows patterns, not causes, and it is not a forecast for this festival. |
| **External, unverified** | Guidance from outside sources that we have not independently checked. It is directional only (see section 10). |
| **Assumption** | Our own judgement. No data behind it. |

Some rows are labelled "Dataset" but still apply a haircut, which is an assumption. For example, warm conversion rates are based on observed rates but set slightly lower. The label shows where the evidence comes from, not that the number is certain.

---

## 3. The dataset: cleaning and key observations

**Cleaning rules**
- Deduplicate by ID after import retries: 3 interaction rows and 2 history rows were removed.
- Histories are full-state versions. We use the latest eligible version per entity as of the evidence date (default 11 Apr 2025, the day before the dataset festival), so there is no leakage from later records.
- Names are not unique. Brands, contacts, opportunities, responding brands, qualified brands and confirmed deals are different populations and are never mixed.
- A positive reply is not qualification. The reported partnership value is **not** proof that money arrived.
- **There is no payment data.** Actual cash collected is unknown.

**Observations (Dataset)**
- 180 brands, 270 contacts and 58 opportunities (25 warm-origin, 33 cold-origin). 4 opportunities are in-kind.
- 24 signed deals with ₹22.4L reported value. Sizes run from ₹35K to ₹2L, with a median of ₹92.5K and a mean of ₹93.3K. 21 of the 24 are at or below ₹1.25L.
- **Warm: 24 of 25 opportunities signed.** The warm channels are partner introductions, the partner interest form and creator referrals. 44 brands were approached and 36 meetings held.
- **Cold: 0 of 33 opportunities signed.** All 6 cold losses were at ₹1.25L. 8 cold opportunities were still in negotiation 12–64 days before the festival, while warm deals closed in under 14 days. The zero is not a timing artefact.
- The channel comparison is **observational, not causal**. Price band and channel are tangled: warm deals at ₹1.25L or above won 4 of 4. Higher-priced deals succeeded when they came through warm relationships in this sample. That does not mean price is a ceiling.
- **12 warm brands had a meeting but never got an opportunity.** This is the basis for bet 1. The cause is unknown.
- 5 brands were touched by both warm and cold outreach. In all 5 the warm touch came first and LinkedIn followed about 9 days later, which is wasteful duplicate outreach (bet 4).
- "Qualification" equals "meeting held" in every channel, so it is a weak leading indicator. The qualified-brands goal was met (60 vs 55) while confirmed deals missed (24 vs 28). The qualified-brands actual is final status, not cut-off dated.

---

## 4. The model (`RISA_Sponsorship_Model_v3.xlsx`)

### Structure
1. **Wave 1, warm:** warm supply = 44 brands × transferability factor. Brand → meeting → proposal → signed.
2. **Referral wave:** wave-1 signed sponsors × introductions asked × share that produce an introduction. The brand-to-meeting rate is multiplied by a second-degree factor. This wave signs 14 days later.
3. **Capped cold test:** 40 brands. Brand → meeting → proposal → signed, with a low signed rate.
4. **Deal size:** a three-tier menu (₹50K entry, ₹90K core, ₹140K premium). Base mix is 35/50/15, giving ₹83.5K average. Stretch mix is 25/50/25, giving ₹92.5K average.
5. **Cash by cutoff = signed value × collection fraction.** The collection fraction is modelled by payment milestone, not one flat rate.

### Collection fraction
Deposit share is d = 50%, due 7 days after signing. The balance is due 14 days before the festival, and the cash cutoff is the festival start.

Each deal falls into a timing bucket based on when it signs, using signing dates observed in the dataset:
- **s1:** signs early enough for both the deposit and the balance.
- **s2:** owes the whole fee at signing.
- **s3:** signs too late for any deposit date before the cutoff.

```
g = s1·[d·pd + (1−d)·pd·pa·pb]  +  s2·pd·[d + (1−d)·pa]  +  s3·pl
```

| Variable | Meaning |
|---|---|
| pd | Probability the deposit is paid on time |
| pa | Probability the sponsor accepts a balance due before the cutoff |
| pb | Probability the balance is paid on time |
| pl | Probability a very late signer pays in full at signing |

Bucket shares come from the dataset signing dates: wave 1 is 79.2% / 20.8% / 0%, and the referral wave is 50% / 29.2% / 20.8%. The cold and referral signing-date pattern is borrowed from warm deals, which is an assumption.

### Assumptions (base / stretch)

| Parameter | Base | Stretch | Evidence |
|---|---|---|---|
| Warm supply transferability (× 44 brands) | 0.90 | 1.00 | Assumption |
| Warm brand → meeting | 80% | 82% | Dataset (observed 36/44 = 82%), haircut |
| Warm meeting → proposal | 65% | 75% | Dataset (observed 69%) |
| Warm proposal → signed | 88% | 90% | Dataset (observed 96%), haircut for small sample |
| Introductions asked per signed sponsor | 1.5 | 2.0 | Assumption |
| Share of asks that produce an introduction | 30% | 40% | External, unverified (referral benchmarks 30–50%) |
| Second-degree factor | 0.70 | 0.80 | Assumption |
| Cold brands approached | 40 | 40 | Our cap |
| Cold brand → meeting | 15% | 18% | Dataset-informed |
| Cold proposal → signed | 3% | 6% | Assumption (observed 0 of 33) |
| Tier mix entry / core / premium | 35/50/15 | 25/50/25 | Assumption |
| Deposit paid on time (pd) | 85% | 92% | Assumption |
| Balance before cutoff accepted (pa) | 60% | 75% | Assumption (some brands pay after a post-event report) |
| Balance paid on time (pb) | 85% | 90% | Assumption |
| Very late signer pays in full (pl) | 50% | 60% | Assumption |
| Anchors | 0 | 2 | Assumption; upside line only, not in the base case |

### Outputs

These were evaluated independently on 28 Nov 2026: 0 error cells in 5,645 formulas, and every check cell equals 0.

| Stage | Base | Stretch |
|---|---|---|
| Brands approached | 87.8 | 103.5 |
| Meetings | 42.2 | 56.1 |
| Proposals | 29.6 | 43.8 |
| Expected signed deals | 20.9 | 33.4 |
| Signed value | ₹17.46L | ₹30.91L |
| **Expected cash by cutoff** | **₹11.29L** | **₹23.78L** |
| Collection ratio (cash / signed) | 64.6% | 76.9% |

Fractional counts such as 20.9 deals are **expected values**. A real outcome is a whole number.

The ₹11.3L and ₹23.8L are **scenario outputs, not promises or forecasts**. With no payment data, actual cash collected is unknown until payment records exist.

### Memo items, never counted as cash
- **In-kind support:** about ₹60K, tracked separately.
- **Anchors:** each closed anchor nets only about ₹20K after the tier it replaces and ₹40K of displaced exclusivity revenue. Two anchors add about ₹0.1L to stretch cash, giving ₹23.88L. They are not in the base case.

---

## 5. Base to stretch bridge (+₹12.5L)

The gap between base (₹11.29L) and stretch (₹23.78L) is ₹12.49L. It is split across six groups of assumptions.

The groups interact, so the order in which you switch them from base to stretch changes each one's apparent share. We therefore averaged each group's contribution over **all 720 orderings** (a Shapley-style split). The parts add up to the full gap.

| Component | ₹ lakh | Evidence |
|---|---|---|
| Warm conversion (brand → meeting → proposal → signed) | +3.72 | Dataset |
| Capped cold test | +0.16 | Dataset |
| Referral engine | +2.14 | External, unverified |
| Warm supply carries over | +1.75 | Assumption |
| Tier mix | +1.72 | Assumption |
| Payment behaviour (pd, pa, pb, pl) | +3.00 | Assumption |
| **Total** | **+12.49** | |

About half of the gap (₹6.5L of ₹12.5L, from supply, tier mix and payment behaviour) rests on assumptions alone. That is why the base case is the operating target and the stretch is an ambition to steer by.

The bridge was computed from the v3 workbook and reproduces the model totals exactly. The slides show it rounded to one decimal.

---

## 6. Potential sponsors, their motivations and our selection criteria (slide 1)

**Who the potential sponsors are (dataset).** The dataset's 180 brands split evenly across five industries: food and beverage (37), mobility (36), consumer products (36), media (35) and education (35), plus one personal-care brand. The decision-makers we reach are **Brand Marketing Leads** and **Partnerships Managers** (the only two contact titles in the data).

**How each industry performed (dataset, as of 11 Apr 2025).**

| Industry | Brands | Warm first touch | Opportunities | Signed | Signed value | Median deal |
|---|---|---|---|---|---|---|
| Food and beverage | 37 | 10 | 12 | 6 | ₹5.5L | ₹97.5K |
| Mobility | 36 | 9 | 11 | 5 | ₹4.9L | ₹1.05L |
| Consumer products | 36 | 9 | 12 | 5 | ₹4.5L | ₹90K |
| Media | 35 | 8 | 10 | 4 | ₹2.85L | ₹77.5K |
| Education | 35 | 7 | 11 | 3 | ₹2.65L | ₹90K |
| Personal care | 1 | 1 | 2 | 1 | ₹2.0L | ₹2.0L |

Signed value here includes the 4 in-kind deals, so it sums to ₹22.4L rather than the ₹20.0L of cash deals.

**What this tells us.** Industry separates winners from losers only weakly (3 to 6 signed deals each). The **route in** separates them strongly: warm-origin opportunities signed 24 of 25, cold-origin 0 of 33, in every industry. That shapes the criteria below. It is an association in synthetic, observational data, not proof of cause.

**Why brands sponsor a college festival (external guidance plus our judgement; not in the dataset).**

| Motivation | What the brand wants | What we offer |
|---|---|---|
| Reach and trial among 18–24-year-olds | Sampling, first purchase, app installs | Stalls, sampling slots, QR offers |
| Brand affinity and visibility | Being seen at a youth event | Stage branding, social posts, creator content |
| Lead generation and recruitment (education, mobility) | Sign-ups and campus hiring | Registration desks, data-consented lead capture |
| Content | Assets for their own channels | Creator coverage and a post-event report |

The post-event report matters for cash too. Some brands prefer to pay part of the fee after it, so the balance being paid before the festival is modelled as its own probability.

**Selection criteria, in priority order (our framework, grounded in the dataset where possible).**
1. **A warm route in:** an introduction, an inbound form, a creator referral, or a past sponsor. This is the strongest observed predictor (24 of 25 vs 0 of 33).
2. **A reachable decision-maker:** a Brand Marketing Lead or Partnerships Manager. A reply alone is not qualification.
3. **Category fit with a student audience:** food and beverage, mobility, consumer products, media and education all converted. Prefer categories where sampling or sign-ups give the brand a measurable result.
4. **Budget fit:** able to take a core tier (about ₹90K, close to the observed median signed deal of ₹95K for cash deals) or above.
5. **Payment readiness:** willing to pay a 50% deposit at signing and the balance 14 days before the festival. This protects the cash target, not just signed value.
6. **No category conflict:** one anchor per category at most, priced net of the exclusivity revenue it displaces.

Cold brands are not excluded. They enter only through the capped 40-brand test, with a stop rule (bet 5).

---

## 7. Slide 2: five ranked bets

**Ranking rule (our judgement).** Score = cash at stake × evidence weight, where dataset = 1.0, external = 0.5 and assumption = 0.25. Ties would go to the bet that produces cash sooner.

| # | Bet | Cash at stake | Evidence | Score |
|---|---|---|---|---|
| 1 | Rescue stalled warm brands | ₹3.72L (warm conversion) | Dataset | 3.72 |
| 2 | Standard tiers and milestone terms | ₹4.72L (payment ₹3.00L + tier mix ₹1.72L) | Assumption | 1.18 |
| 3 | Referral ask at signing | ₹2.14L | External | 1.07 |
| 4 | Keep warm supply flowing | ₹1.75L | Assumption | 0.44 |
| 5 | Capped cold test | ₹0.16L | Dataset | 0.16 |

**Cash at stake is not spend.** It is each bet's share of the ₹12.5L bridge: the cash at risk if the bet's assumptions do not hold. It is not a guaranteed gain.

**Per-bet details**

| # | Effort (our estimate) | Budget | Timeline | Test | KPI |
|---|---|---|---|---|---|
| 1 | Low | ₹0 | Weeks 1–3 | Send the standard 3-tier offer within 7 days to all 12 stalled warm brands | Meeting-to-proposal 70%+ |
| 2 | Medium | ₹0 | Weeks 1–2, then every proposal | Use on every new proposal | Deposit paid within 7 days 85%+ |
| 3 | Low | ₹0 | Weeks 2–8, from the first signing | Ask the first five signers | Introductions per ask 30%+ |
| 4 | Low | ₹0 incremental; uses shared tooling | Continuous | Weekly duplicate-outreach check | Duplicate touches: 0 |
| 5 | Medium, capped | ₹0 | Weeks 2–3 | Week 2–3 checkpoint | 2+ proposals from 40, else stop |

Effort labels are our estimates.

**Budget.** The bets cost ₹0 in incremental cash, and the team needs about ₹11.3K of shared tooling. Both are true, at different levels:

| Item | Amount | Status |
|---|---|---|
| Incremental cash spend per bet | ₹0 | Every bet runs on team time, existing relationships and the standard offer |
| Shared tooling: hosting, domain and professional email (Hostinger plan, 48 months, incl. GST) | about ₹11.3K | **Assumption.** The price came from a reseller blog and has not been checked on the vendor's page. It is needed for credibility and inbox delivery and is shared across all bets. |
| **All-in spend** | **about ₹11.3K** | About 1% of base cash |

The assignment gives no budget figure, only "limited time, budget, and resources", so this budget is our proposal.


**Dependencies, overlap and the biggest risk per bet (slide 2 and slide 3 ask for these).**

| # | Depends on | Overlaps with | Biggest risk | Early warning |
|---|---|---|---|---|
| 1 Rescue stalled warm brands | Bet 2's standard offer being ready in week 1 | Bet 4 (same warm pool); count each brand once | The 12 brands stalled for a reason we cannot see (fit, budget, timing) | Meeting-to-proposal under 55% after the first offers |
| 2 Standard tiers and milestone terms | None; it is the base for 1, 3 and 5 | All bets use its offer and terms | Sponsors refuse a deposit or a pre-festival balance and want to pay after the event | Deposit within 7 days under 70%; balance acceptance under 60% |
| 3 Referral ask at signing | Signed sponsors from bets 1 and 2 (no signings, no asks) | Bet 4 (both create warm supply); de-duplicate introductions | Sponsors are unwilling to introduce peers; the 30% rate is external and unverified | Introductions per ask under 15% after 10 asks |
| 4 Keep warm supply flowing | Shared tooling (form, email) | Bets 1 and 3; the dataset showed 5 brands touched by both warm and cold outreach | Duplicate or mistimed outreach damages warm relationships | Any duplicate touch in the weekly check |
| 5 Capped cold test | Bet 2's offer; the effort cap | None by design; cold brands are kept out of the warm lists | Effort leaks from warm work into a channel that signed 0 of 33 | Fewer than 2 proposals from 40 brands at the week 2–3 checkpoint, which triggers stop |

**How the ranking handles these.** Bet 2 ranks second on score but goes live first, because bets 1, 3 and 5 depend on its offer. Bets 3 and 4 overlap on warm supply, so their cash at stake is split in the bridge rather than double counted. Bet 5 is capped, so its downside is bounded effort, not cash.

**Rejected levers**

| Lever | Why rejected | Evidence |
|---|---|---|
| Broad cold blasts | 0 of 33 cold opportunities signed | Dataset |
| Price discounts | A 5% early-signing discount changes expected cash by only +0.6% (base, about ₹6.7K) and +0.2% (stretch, about ₹3.9K), within noise | Model |
| Costly early-signing bonus bundle | Costed at ₹12K per receiving sponsor, including opportunity cost, it **loses about ₹1.19L (base) and ₹2.37L (stretch)** | Model |
| Steering by "qualified brands" | Goal met (60 vs 55) while deals missed (24 vs 28) | Dataset |
| Counting in-kind support as cash | It is not cash; tracked separately (about ₹60K memo) | Definition |
| Anchors in the base case | Upside only; about ₹20K net each | Model |

---

## 8. Slide 3: signals, thresholds and decisions

All thresholds are **our proposals**, set from the dataset where it has evidence.

On the slide, the seven signals sit in four groups. Each signal has a Scale (green), Change (amber) and Stop (red) threshold. Grey dashed cells mark rules that are deliberately not set yet.

| Group | Signal | Basis | Scale | Change | Stop |
|---|---|---|---|---|---|
| Pipeline conversion | Meeting-to-proposal rate | Ranks 3rd in the points-mode sensitivity | 70% or more | 55–70%: fix the offer | Under 55%: rebuild the pitch |
| Velocity and channel tests | Days in negotiation | Warm deals closed in under 14 days | Under 14 days | 14–21 days: escalate | Over 21 days: move to nurture |
| Cash collection | Deposit paid within 7 days | Ranks 6th in the sensitivity | 85% or more | 70–85%: personal follow-up | Under 70%: full payment at signing |
| Cash collection | Balance accepted before the festival | Our assumption (60%) | 60% or more | Under 60%: late signers pay in full | *No stop rule set* |
| Target pace | Cash vs path to ₹11.3L | The target itself; needs payment records | On or above the path | 10%+ behind: review the bets | *No stop rule; escalate to a plan review* |
| Velocity and channel tests | Cold test at week 3 | Cold signed 0 of 33 | 2+ proposals from 40 | Review at the checkpoint (week 2–3) | 0–1 proposals: stop the test |
| Velocity and channel tests | Referral introductions per ask | External benchmark, unverified | 30% or more | 15–30%: new ask script | Under 15% after 10 asks: stop |

The slide's honesty rule box states: actual cash is reported as "unknown" when payment records are absent and is never inferred from signed value.

**Gaps, flagged rather than filled**
1. **Cold test, change band.** There is no numeric amber band. The rule is a review at the week 2–3 checkpoint, which is deliberate because the test is binary at the checkpoint.
2. **Balance accepted, stop rule.** None is set. The change rule (ask late signers to pay in full) is the only action.
3. **Cash vs path, stop rule.** Only an escalation exists (a plan review). The cash path itself needs **payment records**. Until they exist, the dashboard and assistant must report actual cash as **"unknown"** and may show only expected cash from the model, clearly labelled.
4. **Week-by-week cash path.** The path to ₹11.3L is not yet built. It would follow from the deposit and balance due dates per signing week.

**Sensitivity basis.** In points mode, each probability is moved ±10 percentage points, giving this base-case ranking:
1. Average deal size
2. Supply factor
3. Meeting → proposal
4. Brand → meeting
5. Proposal → signed
6. Deposit on time

Balance acceptance ranks 8th and pl ranks last. Relative mode (±20%) ranks the conversion rates higher. The earlier guess that balance acceptance is the most important assumption is **not** supported by either method.

**Honesty rule for the AI assistant.** It answers only from available records and drafts tasks that a human confirms. If payment records are absent, it reports actual cash as **"unknown"** and never infers cash from signed value.

---

## 9. Design notes

- **Typography and colour:** Geist (SIL Open Font License) with dark ink (#0B1324), off-white and RISA Blue Ribbon (#0055FF). Green, amber and red are used only for scale, change and stop status. The product UI uses the same system.
- **Imagery:** the only photo is the author's headshot.
- **Layout:**
  - **Slide 1:** the base and stretch targets, the funnel, the base-to-stretch bridge, and the path from signature to cash.
  - **Slide 2:** the five ranked bets with cash at stake, effort, budget, timeline, test and KPI, plus the rejected levers.
  - **Slide 3:** the seven signals with scale, change and stop thresholds, the weekly loop, and how the dashboard and AI support each decision.
- **Production:** the first draft of the deck was generated from code. The author finished the final layout and wording in their own slide editor.

---

## 10. External sources (all unverified)

These were found through web search and have **not** been opened or checked page by page. They are directional only and mostly cover B2B or non-campus contexts.

| Topic | Source | Used for |
|---|---|---|
| Indian college-fest sponsorship practice | youthfluence.in college-fest guide; contarctica.com; unifesto.app (sample tiers: title ₹3–10L, associate ₹1–3L, illustrative) | Start 2–3 months early; pay part before and part after the fest |
| Package design | guidebook.com, seatfun.com, sponsorflo.ai, anyroad.com | 3–4 tiers, with entry at about 15–25% of the top tier |
| Warm vs cold, referrals | gasimo.org, martal.ca, launchleads.com, thepod.fm | Warm introductions convert far better on first meetings; referral asks succeed 30–50% of the time (the source of the 30% / 40% assumption) |
| Payment terms | insidermedia.com (50% on signing, balance before the event); optimizely.com (net-30 or before the event); events.com (agreement clauses) | Deposit plus balance structure |
| Further reading, not opened | sponsorshipcollective.com, cvent.com, HubSpot sponsorship emails, Salesforce pipeline stages | None |
| Tooling price | Hostinger plan pricing via a reseller blog | ~₹11.3K shared tooling (check on hostinger.in before relying on it) |

**Important caveat from this research:** some sponsors prefer to pay part of the fee after a post-event report. So "balance paid before the festival" is not guaranteed, and it is modelled as its own probability (pa).

---

## 11. Setup and how to verify

- **Product:** see [product/README.md](product/README.md).
  - **Run locally:** `cd product && ./run.sh` (Python 3.10+), then open http://localhost:8000.
  - **Run online:** deploy `render.yaml` on Render's free plan, with `GEMINI_API_KEY`, `SUPABASE_URL` and `SUPABASE_SECRET_KEY` set as secrets.
- **Workbook:** written with openpyxl, so it has no cached values and Excel recalculates it on opening.
  - It was checked with an independent formula engine (the Python `formulas` library): 0 error cells across about 5,600 formulas.
  - Its outputs match a separate Python calculation.
  - The product's plan model reproduces the same headline numbers: 20.9 / 33.4 deals, ₹17.46L / ₹30.91L signed, ₹11.29L / ₹23.78L cash.

---

## 12. Tools used, and what was reused, modified and verified

| Tool and plan | Used for |
|---|---|
| Claude Code (Anthropic, Claude desktop app) | Data analysis, the workbook build, the first deck draft, all product code, tests, and this README. The author reviewed and edited the final deck. |
| Python 3.12, FastAPI, SQLite, openpyxl (open source) | The product backend, the database and the dataset import |
| `formulas`, pypdf, pypdfium2 (open source) | Independent workbook evaluation and PDF text checks |
| Google AI Studio, Gemini API (**free tier**) | The embedded AI analyst (`gemini-3.5-flash-lite`, with free fallback models) |
| Supabase (**free plan**) | A saved copy of the app's database, so edits survive restarts of the free host |
| Render (**free plan**) | Public hosting of the product |
| GitHub (**free**) | Code and README |
| Tavily / Firecrawl web search | Finding the external sources in section 10 (not verified page by page) |
| Geist font (SIL Open Font License); RISA wordmark from the RISA logo kit | Visual identity |

- **Reused:** the open-source libraries above, used as published; the Geist font; the RISA wordmark.
- **Modified:** nothing third-party. All application code, model logic and analysis were written for this assignment.
- **Verified:**
  - Dataset counts were reconciled after deduplication.
  - The workbook was evaluated independently.
  - The product's figures were checked against the workbook.
  - Every chatbot demo question was run live on the free Gemini tier; the results are in product/README.
- **Not verified:** the external web sources and the tooling price (section 10).

---

## 13. Limitations and open issues

- **No payment data.** Every collection probability is an assumption, and actual cash is unknown.
- **Synthetic, observational dataset.** Channel results are correlations, not causes. A real festival's mix of brands, sizes and timing will differ.
- **Small samples:** 25 warm and 33 cold opportunities. Rates are haircut, but uncertainty remains wide.
- **Range-based sensitivity not done.** Balance acceptance probably varies more than ±10 points, so a range-based sensitivity is a possible refinement.
- **External sources and the tooling price are unverified** (section 10).
- **Effort labels and thresholds** are our judgement.
- **Weekly cash path** for the target-pace signal is not built yet; the product shows cash vs target and the projection instead.
- **Product limitations** (free AI and hosting tiers, no logins, cash unknown without payment records) are listed in product/README.md.
- **Setting:** the brief says to choose a city; we deliberately kept it generic (see the top of this README).
