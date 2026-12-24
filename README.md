<p align="center"><img src="docs/logo.svg" alt="Milao" width="96"></p>

# Milao (মিলাও)

**Finds the money that goes missing between a shop, its payment wallets and its bank, and asks a person when it isn't sure.**

**[Open the live demo](https://milao-demo.onrender.com)** · Developed by **Mahmudul Hasan Pulok**

The free server sleeps when nobody is using it, so the first page can take a minute.

*Milao* is Bangla for "make it match", what a shopkeeper says about the accounts at the end of the day.

![Milao's first screen: how much money does not add up, and why](docs/today.png)

> All data in this project is **simulated**. The shop, its customers and its payment providers are invented, and no real shop uses Milao yet.

## The problem

Many online shops in Bangladesh take orders by message. The customer pays by mobile wallet and types the transaction ID (TrxID) into the chat. Then:

- the ID has a typo, or is only the last few characters, or is missing
- two orders use the same TrxID, or the TrxID was made up
- the payment arrived but the notification didn't, so the order says unpaid
- the wallet pays out late, takes too much fee, or sends the bank the wrong amount

Milao compares three records (orders, wallet payments, bank deposits) and opens a case for each of eleven kinds of mismatch.

## What is different about it

Payment reconciliation tools already exist, and most match with fixed rules. A rule always gives an answer, even when two payments fit equally well.

Milao scores every possible pairing and knows how sure it is. It accepts a match only above a threshold that was calibrated to keep wrong matches under 0.05%. Everything else goes to a person, with the likely payments listed and the reasons for each.

![A case Milao was not sure about, with two possible payments and the reasons for each](docs/case.png)

Results on ten simulated live-sale shops (31,355 hand-typed payments, where many people pay the same price in the same hour):

| Method | Wrong matches | Matched correctly |
|---|---:|---:|
| Exact TrxID only | 66 (0.29%) | 72.3% |
| Fixed rules | 1,100 (3.52%) | 96.1% |
| Milao, always deciding | 115 (0.37%) | 98.0% |
| **Milao, asking when unsure** | **15 (0.05%)** | **97.4%** |

The simulator plants every fault, so the right answers are known, but real customers will behave differently. The fixed-rules baseline is my own version of a typical script. When the simulated customers become far more careless than the calibration data, Milao's error rises to 0.18%, over its target. That is the sign to recalibrate. Run `milao benchmark` to reproduce every number.

<img src="docs/phone.png" alt="The same screen on a phone, in Bangla and in the dark" width="260" align="right">

## Try it

**Online:** [milao-demo.onrender.com](https://milao-demo.onrender.com). Everyone shares the same invented shop, and it starts fresh each time the server wakes.

**Windows:** double-click `start.bat`. It needs [uv](https://docs.astral.sh/uv/) or [Python 3.11+](https://www.python.org/downloads/). Your browser opens by itself.

**macOS and Linux:** `./start.sh`

**Docker:** `docker compose up --build`, then open http://localhost:8000.

A fresh copy from GitHub does not contain the built pages. Build them once with `npm ci && npm run build` in `frontend/` (Node 24). Docker does this for you.

The demo opens with an invented shop of 3,000 orders. Enter as **Nadia** to work on cases, **Karim** to approve large ones, **Rahima** to see everything as the owner, or as a guest who can only look.

## What is built, and what is planned

| | Feature | Status |
|---|---|---|
| Matching | Scores every pairing, explains each score, asks when unsure | Built |
| Cases | Eleven kinds of problem, each with evidence, a decision and a message for the customer | Built |
| Two people | Decisions over ৳5,000 need a second person | Built |
| Books | Double-entry ledger, each entry sealed to the one before it | Built |
| Reports | Monthly report on screen, on paper and in Excel | Built |
| Ask Milao | Questions in English, Bangla or Bangla typed in English letters, answered from the shop's own records | Built |
| Claude | Optional: Claude words the answers, and a reply with a number that isn't in the records is thrown away | Built, tested with a stand-in and not yet with a real key |
| Languages | Every screen in Bangla and English, light and dark, on phones and computers | Built |
| People | Four roles, two-step sign-in, signing out lost devices | Built |
| Privacy | Phone numbers encrypted, hidden until asked for, and erased on request | Built |
| History | Who did what, sealed against changes | Built |
| Cloud | Docker, PostgreSQL, automatic https, encrypted backups to any S3-compatible store | Built; the live demo runs on Docker with SQLite. PostgreSQL and backups are tested, but not yet on a live server |
| Live demo | A public link anyone can open: [milao-demo.onrender.com](https://milao-demo.onrender.com) | Built |
| Statement import | Reading bKash and Nagad statements as they are | Planned; files must be converted to Milao's columns today |
| Sending money | Making refunds, contacting providers | Not planned; Milao records decisions and people carry them out |

## How it works

```mermaid
flowchart LR
  W[Signed webhooks] --> I[Intake: each record once]
  C[CSV files] --> I
  I --> DB[(PostgreSQL or SQLite)]
  DB --> E[Engine: pure function]
  E -->|sure| M[Matches]
  E -->|not sure, or wrong| K[Cases]
  K -->|decide, approve| P[Person]
  M --> L[Double-entry ledger, hash-chained]
  P --> L
  L --> R[Reports and Ask Milao]
```

| Part | Where | What to look at |
|---|---|---|
| Matching | `backend/milao/matching/matcher.py` | candidate lookup, scoring, one-to-one assignment, confidence |
| Calibration | `backend/milao/matching/calibrate.py` | choosing the threshold with a statistical guarantee |
| Reasons | `backend/milao/explain.py` | splitting a score into clues that add up exactly |
| Checks | `backend/milao/engine.py` | the eleven kinds of mismatch, with no database code |
| Ledger and history | `backend/milao/ledger.py`, `history.py`, `chain.py` | balanced entries, tamper checks |
| Decisions | `backend/milao/service.py` | second-person approval, claims that reverse themselves |
| Encryption | `backend/milao/crypto.py` | sealed columns, replacing keys without stopping |
| Accounts | `backend/milao/accounts.py` | sessions, two-step codes, limits on guessing |
| Assistant | `backend/milao/assistant/` | answers without AI; Claude's reply is checked before anyone sees it |
| Web layer | `backend/milao/web/` | roles, security headers, logs, monitoring |
| Pages | `frontend/src/` | React and TypeScript, no UI library and no chart library |

The reasons behind the main choices are in [docs/DESIGN.md](docs/DESIGN.md). Security is described in [SECURITY.md](SECURITY.md). To put it online, read [docs/CLOUD.md](docs/CLOUD.md). While Milao runs, its API is documented at `/api/docs`.

## Tests

```
cd backend
uv sync --extra dev
uv run pytest -n auto          # SQLite
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost uv run pytest -n auto

cd ../frontend
npm ci && npm run check && npm test && npm run build
npx playwright install chromium && npm run test:screens
```

- **175 server tests**, on SQLite and on PostgreSQL. They include property-based tests (record order never changes the result; no payment is used twice) and races (six people decide the same case at once, eight copies of a webhook arrive together).
- **24 browser tests, each run twice**: in English, light, on a computer, and in Bangla, dark, on a phone. They press the buttons as a person would, and check every page for accessibility faults, sideways scrolling and browser errors.

GitHub Actions runs all of them on every change, looks for packages with known weaknesses, and builds and starts the Docker version.

## Limits

- Not used by a real shop yet. The model should be calibrated on real, checked matches first.
- A run reads every record. 10,000 orders take 0.4 seconds to match and 100,000 take 11; much larger shops would need a date window.
- Providers' files must be converted to Milao's CSV columns. There are no ready-made importers.
- Decisions are recorded, not carried out: Milao does not send refunds or contact providers.
- No outside security review has been done.

## Author

Developed by **Mahmudul Hasan Pulok** ([mahmudulhasanpulok33@gmail.com](mailto:mahmudulhasanpulok33@gmail.com)).

## Licence

Copyright © 2026 Mahmudul Hasan Pulok. **All rights reserved.** You may read the code and try it privately. You may not copy, reuse, publish or sell it, or present it as your own, without written permission. The full terms are in [LICENSE](LICENSE).
