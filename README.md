# BU Transfer Credit Evaluation

An email-first, agent-driven system that evaluates transfer credit for Boston University. A student emails a transcript; the system opens a case, reads the transcript, applies the transfer rules, looks up approved equivalencies, asks for a syllabus only when one is needed, compares the course with BU's catalogue, sends a decision packet to the right faculty evaluator, records the evaluator's confirmed decision, and keeps the student informed by email. A small web portal lets staff see where everything stands and lets each student see their own courses and results.

Everything configurable (rules, evaluators, students, email templates, folder map, prices) lives in **PostgreSQL tables (Supabase)** and is edited in the Supabase Table Editor / SQL Editor, not in code. All data in this repository is **synthetic**.

## How a case flows

```
student email ─► routing rules ─► intake (read transcript, apply rules)
                                      │
            approved equivalency? ────┤── yes ─► ready to post
                                      │ no
                          syllabus request ◄─► student reply
                                      │
                BM25 retrieval + model comparison (evidence quotes verified in code)
                                      │
                    evaluator packet (signed decision token) ─► reply ─► read-back ─► CONFIRM
                                      │
                    status emails ─► posting list for staff ─► POSTED <case> closes the case
```

Gmail folders (`BU-Transfer/01-Intake` … `08-Closed`) act as the status board; a sweep keeps each case's emails in the folder of its current status.

## Repository layout

Layered by responsibility. Dependencies point inward: `domain` imports nothing else; `data`, `mail` and `agents` import `domain`; `application` orchestrates them; `bootstrap` wires everything together and `cli` is the entry point.

```
├── transfer_agent/            the application package        (python -m transfer_agent)
│   ├── domain/                BUSINESS LOGIC: routing, rules engine, deadline policy, matching checks, decision parsing,
│   │                          status wording. No I/O, fully unit-tested.
│   ├── data/                  DATA ACCESS (Supabase PostgreSQL, psycopg 3)
│   │   ├── connection.py          connection factory, session, query helpers
│   │   ├── repositories/          one repository per aggregate (cases, courses, packets, ...)
│   │   ├── schema/                schema.sql + schema migrator (creates the tables on first run)
│   │   └── loaders/               course-match workbook loader
│   ├── mail/                  INTEGRATION: Gmail IMAP/SMTP gateway, email template rendering
│   ├── agents/                INTEGRATION: model-backed agents (transcript parsing, course matching, reply reading)
│   │   ├── llm/                   Claude clients (API and Claude Code CLI backends), options, model ping
│   │   └── documents/             PDF text extraction
│   ├── application/           USE CASES: the case workflow stages and services (intake, matching, packets, posting, reminders)
│   ├── infrastructure/        RUNTIME: mail loop, status board, guarded mail sender, file store, folder setup
│   ├── web/                   PRESENTATION: FastAPI status page, student portal, sign-in
│   ├── bootstrap/             COMPOSITION ROOT: settings (config.py, appsettings.json) and the service container
│   └── cli/                   ENTRY POINT: command-line flags (main.py, commands.py) and diagnostics/ (self-tests, evals, demo)
├── tests/                     pytest, mirrors the package (domain, data, mail, agents, application, infrastructure, web, bootstrap, cli)
├── tools/seed_data/           generates the synthetic transcripts and syllabi (reportlab)
├── supabase/schema.sql        copy of data/schema/schema.sql for the Supabase SQL Editor
├── data/                      synthetic sample data and the BU course-match workbook
└── docs/                      ARCHITECTURE.md, design/ (specs, porting notes), reports/, project/
```

## Setup

### 1. Prerequisites

| Need | Why |
|---|---|
| Python 3.11+ (3.14 tested) | run |
| A Supabase project (PostgreSQL 15) | all state, rules, templates and data; the schema is created automatically on first run (or paste `supabase/schema.sql` into the SQL Editor). Open the Table Editor to view and edit tables |
| A Gmail mailbox with 2-Step Verification and an App Password | the intake mailbox students and evaluators write to (IMAP/SMTP) |
| An Anthropic API key | transcript reading, course comparison, reading free-text replies (default model `claude-haiku-5-5`) |

### 2. Install and test

```bash
python -m venv .venv && .venv\Scripts\activate      # optional
pip install -r requirements.txt
python -m pytest                                      # no database, mail or network needed
```

### 3. Settings and secrets

Non-secret settings are in `transfer_agent/bootstrap/appsettings.json` (mailbox address `Mail:User`, `Anthropic:Model`, workbook path, database connection string `Database:ConnectionString`, empty by default: it is a secret, set it in `config.local.json`).

**Secrets** go in `config.local.json` at the repository root (git-ignored). Copy `config.local.example.json` and fill it in:

```json
{ "Database": { "ConnectionString": "postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require" },
  "Mail": { "AppPassword": "<gmail app password>" },
  "Anthropic": { "ApiKey": "<anthropic api key>" },
  "Decision": { "HmacKey": "<32+ random characters>" } }
```

Any setting can also be an environment variable with `__` for `:` (for example `Anthropic__ApiKey`), or a command-line override such as `--Web:Enabled=true`. Precedence, lowest to highest: appsettings.json, config.local.json, environment, command line. `Database:ConnectionString` is the direct Postgres connection of your Supabase project: Project Settings > Database > Connection string > **Session pooler** (port 5432), with `sslmode=require`. The old name `Sql:ConnectionString` is still read as an alias.

### 4. Prepare the database and the mailbox (once)

Each command creates the database schema if missing (`transfer_agent/data/schema/schema.sql`, idempotent; `supabase/schema.sql` is an identical copy you can paste into the Supabase SQL Editor) and is safe to repeat. Row Level Security is switched on for every table with no policies: the app connects as the `postgres` role (bypasses RLS) while Supabase's public REST API sees nothing.

```bash
python -m transfer_agent --load-workbook          # BU and peer-school courses from data/BU_Transfer_Program_Course_Match.xlsx
python -m transfer_agent --load-bu-syllabi        # BU course syllabi (data/synthetic/syllabi) used by the matcher
python -m transfer_agent --seed-equivalencies     # a few approved past decisions, so the "already decided" path can be shown
python -m transfer_agent --setup-folders          # creates the BU-Transfer/01-Intake ... 99-Quarantine folders in the mailbox
```

Then, in the Supabase Table Editor, put real addresses in the tables the demo fills with test values:
- `students`: the students allowed to send transcripts.
- `evaluators`: one evaluator per department.
- `rule_settings`: the keys `admin.emails` (staff who may sign in to the dashboard), `staff.posting_email` and `staff.alert_email`, and the model prices `llm.price_*`.

## Running

```bash
python -m transfer_agent                          # the live worker: mail loop, reminders, staff alerts
python -m transfer_agent --Web:Enabled=true       # also serve the portal at http://localhost:8080/BUCreditTransfer
```

To try the system, email a transcript PDF from an address in `dbo.students` to the intake mailbox. A receipt with a case ID comes back within a minute or two, and each later step arrives by email. Sample transcripts are in `data/synthetic/transcripts/`.

Only one worker may read the mailbox at a time. The same entry point runs checks selected by a flag:

| Flag | What it does |
|---|---|
| `--demo` | runs the whole flow on temporary data and writes `docs/reports/Demo_Run_Report.md` |
| `--metrics` | prints the measured numbers (`--write` saves them to `docs/reports/Metrics_Report.md`) |
| `--intake-test`, `--alerts-test`, `--auth-test` | end-to-end checks against the database with a stand-in mailbox (nothing is sent) |
| `--parse-test`, `--content-test`, `--format-test`, `--rules-demo` | transcript parsing and rules checks on the synthetic transcripts |

> Some flags send real email (`--packet-case`, `--posting-run --send`, `--status-case --send`). A flag the host does not recognise starts the live mail loop, so do not guess flags.

Regenerate the synthetic documents with `python -m tools.seed_data` (writes to `data/synthetic_regenerated` by default).

## Web portal

Enabled with `Web:Enabled=true`. Staff and students sign in with a one-time code emailed to them (no passwords). Staff (the `admin.emails` setting) see the dashboard and the AI metrics; a student sees only their own courses and results. `/health` is the only other public endpoint. Details: [docs/DEPLOY.md](docs/DEPLOY.md).

## Deployment

The app runs locally against a Supabase (PostgreSQL) database; nothing else needs to be hosted. The earlier .NET/Azure version (and its Azure deployment assets) was removed after the Python port was verified; it remains in git history. For an unattended deployment, run `python -m transfer_agent` as a service and set `Anthropic:Backend` to `api` with an API key (the `cli` backend needs a logged-in Claude Code on the same machine). Porting notes: [docs/design/python-port.md](docs/design/python-port.md).

## Documentation

| | |
|---|---|
| [docs/design/discovery.md](docs/design/discovery.md) | **discovery: the problem, users, requirements and scope** |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | **how the system is built and why: layers, flow, data model** |
| [docs/design/python-port.md](docs/design/python-port.md) | conventions the Python port followed |
| [docs/design/Email_Transfer_Credit_Solution.md](docs/design/Email_Transfer_Credit_Solution.md) | the solution design |
| [docs/reports/](docs/reports/) | the demo run report and the team response |
| [docs/project/](docs/project/) | the milestone tracker |
