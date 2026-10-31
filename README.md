# BU Transfer Credit Evaluation

An email-first, agent-driven system that evaluates transfer credit for Boston University. A student emails a transcript; the system opens a case, reads the transcript, applies the transfer rules, looks up approved equivalencies, asks for a syllabus only when one is needed, compares the course with BU's catalogue, sends a decision packet to the right faculty evaluator, records the evaluator's confirmed decision, and keeps the student informed by email. A small web portal lets staff see where everything stands and lets each student see their own courses and results.

Everything configurable (rules, evaluators, students, email templates, folder map, prices) lives in **Azure SQL tables** and is edited in SSMS, not in code. All data in this repository is **synthetic**.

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

The code is layered by responsibility. Dependencies point inward: the web portal and services use the business logic, the business logic knows nothing about databases, mail or AI.

```
├── src/
│   ├── TransferAgent.Core/        BUSINESS LOGIC: routing, rules engine, deadline policy, matching checks,
│   │                              decision parsing, status wording. No I/O, fully unit-tested.
│   ├── TransferAgent.Data/        DATA ACCESS: Azure SQL (Dapper) repositories and Schema.sql
│   ├── TransferAgent.Mail/        INTEGRATION: mail gateway (MailKit IMAP/SMTP), email template rendering
│   ├── TransferAgent.Agents/      INTEGRATION: the model-backed agents (transcript parsing, course matching, reply reading)
│   └── TransferAgent.Worker/      HOST: the .NET Worker Service that wires everything together
│       ├── Services/              application services: the case workflow stages (intake, matching, packets,
│       │                          decisions, status, posting), reminders, staff alerts, metrics
│       ├── Infrastructure/        background loops, guarded mail sender, file store, status board, options
│       ├── Web/                   presentation: sign-in, student portal, staff dashboard, AI metrics, the page
│       ├── Tools/                 command-line tools and end-to-end checks run with flags (see Running)
│       └── Program.cs, appsettings.json
├── tests/                         xUnit unit tests (Core, Agents)
├── tools/SeedData/                generates the synthetic transcripts and syllabi (QuestPDF)
├── data/                          synthetic sample data and the BU course-match workbook
├── infra/main.bicep               Azure App Service (infrastructure as code)
├── docs/                          deployment guide, design documents, reports, project tracker
├── azure-pipelines.yml            CI/CD: build, test, deploy
└── TransferAgent.slnx             the solution, grouped by layer (the code locates the repository by this file)
```

## Setup

### 1. Prerequisites

| Need | Why |
|---|---|
| .NET 8 SDK (or newer) | build and run |
| An Azure SQL database (empty is fine) | all state, rules, templates and data; the schema is created automatically |
| A Gmail mailbox with 2-Step Verification and an App Password | the intake mailbox the students and evaluators write to (IMAP/SMTP) |
| An Azure OpenAI resource with a `gpt-4o` deployment | transcript reading, course comparison, reading free-text replies |
| SSMS or Azure Data Studio (optional) | to view and edit the tables |

### 2. Clone, build and test

```bash
git clone <this repository>
cd Beyond_the_Build_Hackathon
dotnet build TransferAgent.slnx
dotnet test tests/TransferAgent.Core.Tests          # 630+ unit tests, no database or network needed
dotnet test tests/TransferAgent.Agents.Tests
```

### 3. Settings and secrets

Non-secret settings are in `src/TransferAgent.Worker/appsettings.json`: the mailbox address (`Mail:User`), the Azure OpenAI endpoint and deployment names, the workbook path. Change them to your own resources.

**Secrets** are never committed. Store them with user-secrets from the repository root:

```bash
dotnet user-secrets set "Sql:ConnectionString"  "<azure sql connection string>"  --project src/TransferAgent.Worker
dotnet user-secrets set "Mail:AppPassword"      "<gmail app password>"           --project src/TransferAgent.Worker
dotnet user-secrets set "AzureOpenAI:ApiKey"    "<azure openai key>"             --project src/TransferAgent.Worker
dotnet user-secrets set "Decision:HmacKey"      "<32+ random characters>"        --project src/TransferAgent.Worker
```

In Azure App Service the same keys are app settings with `__` instead of `:` (for example `Sql__ConnectionString`); see [docs/DEPLOY.md](docs/DEPLOY.md).

### 4. Prepare the database and the mailbox (once)

Run these from the repository root. Each one creates the database schema first if it is missing, and each is safe to repeat.

```bash
dotnet run --project src/TransferAgent.Worker -- --load-workbook          # BU and peer-school courses from data/BU_Transfer_Program_Course_Match.xlsx
dotnet run --project src/TransferAgent.Worker -- --load-bu-syllabi        # BU course syllabi (data/synthetic/syllabi) used by the matcher
dotnet run --project src/TransferAgent.Worker -- --seed-equivalencies     # a few approved past decisions, so the "already decided" path can be shown
dotnet run --project src/TransferAgent.Worker -- --setup-folders          # creates the BU-Transfer/01-Intake ... 99-Quarantine folders in the mailbox
```

Then, in SSMS, put real addresses in the tables the demo fills with test values:
- `dbo.students`: the students allowed to send transcripts.
- `dbo.evaluators`: one evaluator per department.
- `dbo.rule_settings`: the keys `admin.emails` (staff who may sign in to the dashboard), `staff.posting_email` and `staff.alert_email`.

## Running

```bash
dotnet run --project src/TransferAgent.Worker            # the live worker: mail loop, reminders, staff alerts
```

To also serve the web portal locally, enable it and open http://localhost:8080/BUCreditTransfer:

```bash
dotnet run --project src/TransferAgent.Worker -- --Web:Enabled=true
```

To try the system, email a transcript PDF from an address in `dbo.students` to the intake mailbox. A receipt with a case ID comes back within a minute or two, and each later step arrives by email. Sample transcripts are in `data/synthetic/transcripts/`.

**Live deployment:** https://bucredittransfer-hackathon.azurewebsites.net/BUCreditTransfer (health check: `/BUCreditTransfer/health`).

Only one worker may read the mailbox at a time. While the cloud deployment is running its mail loop, don't start a second one locally. The same host also runs checks selected by a flag, for example:

| Flag | What it does |
|---|---|
| `--demo` | runs the whole flow on temporary data and writes `docs/reports/Demo_Run_Report.md` |
| `--metrics` | prints the measured numbers (`--write` saves them to `docs/reports/Metrics_Report.md`) |
| `--intake-test`, `--alerts-test`, `--auth-test` | end-to-end checks against Azure SQL with a stand-in mailbox (nothing is sent) |
| `--parse-test`, `--content-test`, `--format-test`, `--rules-demo` | transcript parsing and rules checks on the synthetic transcripts |

> Some flags send real email (`--packet-case`, `--posting-run --send`, `--status-case --send`). A flag the host does not recognise starts the live mail loop, so do not guess flags.

## Web portal

Enabled with `Web:Enabled=true`. Staff and students sign in with a one-time code emailed to them (no passwords). Staff (the `admin.emails` setting) see the dashboard and the AI metrics; a student sees only their own courses and results. `/health` is the only other public endpoint. Details: [docs/DEPLOY.md](docs/DEPLOY.md).

## CI/CD

`azure-pipelines.yml` builds, runs the unit tests and, on `master`, deploys to Azure App Service through `infra/main.bicep`. Pull requests only build and test. One-time setup, the secrets, and rollback are in [docs/DEPLOY.md](docs/DEPLOY.md).

## Documentation

| | |
|---|---|
| [docs/Discovery.md](docs/Discovery.md) | **discovery: the problem, users, requirements and scope** |
| [docs/DEPLOY.md](docs/DEPLOY.md) | deployment, secrets, sign-in, rollback |
| [docs/design/Email_Transfer_Credit_Solution.md](docs/design/Email_Transfer_Credit_Solution.md) | the solution design |
| [docs/reports/](docs/reports/) | the demo run report and the team response |
| [docs/project/](docs/project/) | the milestone tracker |
