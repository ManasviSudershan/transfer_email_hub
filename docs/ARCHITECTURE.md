# Architecture

How the BU Transfer Credit Evaluation system is built and why. For setup and running see [README.md](../README.md); for deployment see [docs/DEPLOY.md](docs/DEPLOY.md); for the full design rationale see [docs/design/Email_Transfer_Credit_Solution.md](docs/design/Email_Transfer_Credit_Solution.md).

## 1. Design principles

| Principle | What it means in the code |
|---|---|
| **Email is the interface** | Students and evaluators never log in to do work. They send and reply to email; Gmail folders are the status board. The web portal is read-only. |
| **The model proposes, code disposes** | Claude (Anthropic API) only *extracts* (transcripts) and *recommends* (course matches, reply reading). Deterministic code validates every output (`ParseValidator`, `MatchValidator`) and applies every rule (`RulesEngine`, `ProgramRules`). A person always makes the final credit decision. |
| **Pure core, impure edges** | `TransferAgent.Core` has no I/O: no database, mail or AI. It is fully unit-tested. Everything else depends on it, never the reverse. |
| **Configuration is data** | Rules, evaluators, students, email templates, folder map and prices live in PostgreSQL tables (Supabase) and are edited in the Supabase Table Editor. No redeploy to change a rule. |
| **Never lose a message, never act twice** | Every inbound message is claimed once (`processed_messages`); failures route to `98-Human-Review` instead of being dropped; every stage is idempotent and re-runnable by a sweep. |
| **Untrusted input everywhere** | Attachments, syllabi and replies are treated as hostile: sender authentication, attachment policy, prompt-injection wording in prompts and detection, signed decision tokens. |

## 2. System context

```
 Student ──email + transcript──┐                         ┌──► Claude (Anthropic API)
 Evaluator ──decision reply────┤                         │
 Staff ──"POSTED <case>"───────┤     ┌──────────────┐    │
                               ▼     │              │    │
                         Gmail (IMAP/SMTP) ◄────────► TransferAgent.Worker ◄──► Supabase  
                          BU-Transfer/* folders      │ (mail loop, sweep,       (all state, rules,
                                                     │  web portal)              templates, audit)
 Staff / Student ──browser (one-time code)──────────►│
                                                     └──► Local file store (storage/ — transcripts, syllabi)
```

Runs as a single Python process (`python -m transfer_agent`) against a Supabase PostgreSQL database; the mail loop, reminder loop and web host are threads.

## 3. Layers and projects

Dependencies point inward. `Core` references nothing in the solution.

```
                    ┌────────────────────────────────────────────┐
                    │ TransferAgent.Worker   (host, workflow)    │
                    └──┬───────────┬────────────┬────────────┬───┘
                       │           │            │            │
              ┌────────▼───┐ ┌─────▼─────┐ ┌────▼─────┐      │
              │   Data     │ │   Mail    │ │  Agents  │      │
              │ PostgreSQL  │ │ IMAP/SMTP │ │ OpenAI   │      │
              └────────┬───┘ └─────┬─────┘ └────┬─────┘      │
                       └───────────┴────────────┴────────────▼───┐
                                          TransferAgent.Core     │ (pure logic)
                                                                 ┘
```

| Project | Responsibility | Key types |
|---|---|---|
| [transfer_agent/domain](../transfer_agent/domain) | Pure business logic. | `Router`, `RulesEngine`, `ProgramRules`, `DeadlinePolicy`, `CreditConverter`, `GradeAssessor`, `ParseValidator`, `MatchValidator`, `CandidateRetriever` (BM25), `DecisionToken`, `ReplyParser`, `AttachmentPolicy`, `AutoMailDetector`, `OutboundRules`, `StatusReport` |
| [transfer_agent/data](../transfer_agent/data) | psycopg 3 repositories over Supabase PostgreSQL; `schema.sql` and `SchemaMigrator` create and evolve the schema on startup; `WorkbookLoader` imports the BU course-match workbook. | `CaseRepository`, `PacketRepository`, `DecisionRepository`, `EquivalencyRepository`, `RulesConfigRepository`, … |
| [transfer_agent/mail](../transfer_agent/mail) | `ImapMailGateway` over imaplib/smtplib (IMAP/SMTP), template rendering, HTML email layout. | `ImapMailGateway`, `TemplateRenderer`, `EmailLayout` |
| [transfer_agent/agents](../transfer_agent/agents) | The model-backed agents, each behind an interface so stages are testable without the model. | `TranscriptParser`, `ClaudeCourseMatcher` (`ICourseMatcher`), `ClaudeDecisionInterpreter` (`IDecisionInterpreter`), `PdfTextExtractor`, `OutcomeDeriver` |
| [transfer_agent/application](../transfer_agent/application) | Use cases: the workflow stages and services (`MessageProcessor`, `PacketStage`, `PostingStage`, reminders, alerts). | `MessageProcessor`, `PacketStage`, `PostingStage`, `MatchingStage` |
| [transfer_agent/infrastructure](../transfer_agent/infrastructure) | Runtime plumbing: mail loop, status board, guarded mail sender, file store, folder setup. | `MailLoop`, `StatusBoard`, `GuardedMailSender` |
| [transfer_agent/web](../transfer_agent/web) | FastAPI status page, student portal and one-time-code sign-in. | `StatusWeb`, `AuthService`, `StudentPortal` |
| [transfer_agent/bootstrap](../transfer_agent/bootstrap) | Composition root: layered settings and the service container. | `Config`, `Container` |
| [transfer_agent/cli](../transfer_agent/cli) | Entry point and command-line flags; `diagnostics/` holds the self-tests, evals and the demo. | `main`, `commands` |
| [tools/seed_data](tools/seed_data) | Generates the synthetic transcripts and syllabi with QuestPDF. | |
| [tests](tests) | xUnit: `Core.Tests` (630+, no network/DB) and `Agents.Tests` (PDF/column/format extraction). | |

## 4. Runtime: two background loops and an optional web host

`container.py` builds all services once, then starts hosted services depending on configuration:

| Hosted service | Enabled by | Does |
|---|---|---|
| `MailLoop` | `Worker:RunMailLoop` (default `true`) | Polls the intake mailbox; hands each message to `MessageProcessor`; runs `StatusBoard.sweep` to keep folders in step with case status. |
| `ReminderLoop` | same as above | Every **15 minutes** (first run after 45 s): syllabus reminders → matching sweep → evaluator packet sweep → posting list → evaluator reminders → staff alerts. Each step is independent and failures are logged and retried next tick. |
| `StatusWebHost` | `Web:Enabled=true` | Minimal-API web portal (see §10). |

> **Only one worker may read the mailbox.** Two would race on the same messages. Never run two copies against the same mailbox.

Command-line flags (`--demo`, `--load-workbook`, `--intake-test`, …) are dispatched in `main.py` before the loops start; they reuse the same services, sometimes with stand-ins (a recording mail gateway, an offset clock). An unrecognised flag falls through to the live loop.

## 5. The case lifecycle

A **case** is one student's submission, identified by an ID such as `TC-2026-0001` and tagged in email subjects. Its `status` drives which Gmail folder its emails live in.

```
INTAKE ──► NEEDS_INFO            (no readable transcript / wrong file / not theirs)
   │
   ├──► HUMAN_REVIEW             (low parser confidence, unreadable scan, any failure)
   ▼
(rules + equivalency lookup)
   │ approved equivalency exists ───────────────────────────────► READY_TO_POST
   ▼
AWAITING_SYLLABUS ◄─► student reply ──► MATCHING ──► READY_FOR_EVALUATOR
                                                         │
                                                         ▼
                                                   WITH_EVALUATOR ──► DECISION_RECEIVED ──► READY_TO_POST
                                                   (packet sent)      (reply, read-back,     │
                                                                       CONFIRM)               ▼
                                                                                      POSTING_SENT ──► CLOSED
                                                                                      (posting list)   ("POSTED <case>")
```

Status → folder mapping (`StatusBoard.KeyForStatus`, rows in `dbo.status_folders`):

| Status | Folder |
|---|---|
| `INTAKE` | `BU-Transfer/01-Intake` |
| `NEEDS_INFO` | `02-Needs-Info` |
| `AWAITING_SYLLABUS`, `AWAITING_STUDENT` | `03-Awaiting-Syllabus` |
| `MATCHING`, `READY_FOR_EVALUATOR` | `04-Matching` |
| `WITH_EVALUATOR` | `05-With-Evaluator` |
| `DECISION_RECEIVED` | `06-Decision-Received` |
| `READY_TO_POST`, `POSTING_SENT` | `07-Ready-to-Post` |
| `CLOSED` | `08-Closed` |
| `HUMAN_REVIEW` | `98-Human-Review` |
| *(non-case)* | `90-Evaluator-Replies`, `91-Outbound-Log`, `96-New-Institution`, `97-Escalations`, `99-Quarantine` |

Every email of a case is additionally copied to a per-case label `BU-Transfer/Cases/<case id>`.

## 6. Inbound message processing

[`MessageProcessor.process`](../transfer_agent/application/message_processor.py) is the single entry point for every email:

1. **Build facts** (`FactsBuilder`): auto-mail verdict, SPF/DKIM/DMARC result, attachment safety/readability, sender role (student / evaluator / unknown, from `dbo.students` / `dbo.evaluators`), decision tag and token validity, case tag ownership, `POSTED` command, staff sender.
2. **Route** (`Router.RouteInbound`): pure function, ordered rules, first match wins.
3. **Claim** the message in `processed_messages` (`try_claim`); a second claim returns `AlreadyProcessed`.
4. **Act** on the `RouteAction` (one stage per action, below).
5. **File** the email in the folder for the resulting status, copy to the case label, and **complete** the processed record with the outcome text.

### Routing rules (`Router`)

| Rule | Condition | Folder | Action |
|---|---|---|---|
| R1 | Auto-reply, bounce, newsletter, own message | `quarantine` / `outbound_log` | Ignore |
| R2 | Failed SPF/DKIM/DMARC, or executable/macro attachment | `quarantine` | Alert staff (a known, authenticated student with an unsafe file also gets an explanation) |
| R3 | Decision tag + sender on evaluator allowlist + valid token | `evaluator_replies` | Capture decision |
| R3b | Decision tag from anyone else, or bad token | `quarantine` | Alert staff |
| R11 / R11b | `POSTED <case>` from staff / from anyone else | `closed` / `quarantine` | Close posted cases / alert staff |
| R10 | Case tag unknown or owned by another student; evaluator mail with no tag | `human_review` | Human review |
| R4 | Case tag owned by sender + readable document or course link | `matching` | Receive syllabus (or info answer / replacement transcript) |
| R9 | Case tag owned by sender, no attachment | *(unchanged)* | Answer status (or pass an answer to a waiting evaluator question) |
| R6 | No usable attachment | `needs_info` | Ask for a readable transcript |
| R7 | Readable document from a sender not in the roster | `needs_info` | "Use your registered email" |
| R5 | Readable document from a roster student | `intake` | Open case, parse |
| R5b / R8 | *Post-parse:* unknown institution; low parser confidence | `new_institution` / `human_review` | Create unverified institution profile; human review |

`NewInstitution` has no agent yet: such messages are left untouched in the inbox and not marked processed, so the agent can pick them up later.

## 7. Workflow stages

Each stage lives in `src/TransferAgent.Worker/Services/` and is idempotent; a sweep in `ReminderLoop` retries anything a failure left behind.

| # | Stage | Class | What it does |
|---|---|---|---|
| 1 | Intake | `MessageProcessor._open_case` | Reserve case ID (`case_counters`), insert case, hash and store attachments (`AttachmentPolicy`, `SafeFileName`, `LocalFileStore`), send receipt (template `receipt`). |
| 2 | Document review | `DocumentReviewer` | Per document: extract text (`PdfTextExtractor`), check it is a transcript (`ContentCheck`) and the student's own (`NameMatcher`), identify the layout (`FormatMatcher`/`FormatMemory` — a learned format skips work next time), parse with `TranscriptParser`, validate against source text (`ParseValidator`), derive course outcomes. |
| 3 | Rules | `RulesEngine` + `ProgramRules` | Per course: grade, credit conversion, one-year deadline, kind (remedial, exam credit…) → `Eligibility`. Per case: BU-only courses, Economics cap, Biology residency. See §8. |
| 4 | Equivalency | `EquivalencyStage` + `EquivalencyLookup` | Is this school's course already an approved BU equivalent (`equivalency_official`, workbook, past confirmed decisions)? If so skip syllabus and matching. |
| 5 | Syllabus request | `SyllabusRequestStage`, `SyllabusIntake`, `SyllabusReminders` | Ask only for courses that need a syllabus; track requests; remind; escalate; accept files or links. |
| 6 | Matching | `MatchingStage` | See §9. Produces a *recommendation with evidence* per course. |
| 7 | Evaluator packet | `PacketStage` | Group courses by department, send each evaluator a packet with a signed `[DEC-…]` token, versioned so changes supersede older packets. |
| 8 | Decision capture | `DecisionCapture` | See §11. |
| 9 | Status | `StatusStage` + `StatusReport` | Student-facing status emails built from stored state; also answers free-text questions (R9). |
| 10 | Posting | `PostingStage` | Build the posting list for Credit Evaluation staff; staff reply `POSTED <case>` to close. |
| – | Reminders & alerts | `EvaluatorReminders`, `StaffAlerts` | SLA reminders to evaluators, escalations, staff alerts (raised from `staff_alerts`, de-duplicated). |

## 8. Rules engine (deterministic, no AI)

Defaults seed `dbo.rule_settings`; each row has `confirmed` and `source` columns so assumptions are visible.

`RulesEngine.Evaluate` collects an outcome from each rule and takes the **most decisive** (`Eligibility` enum, low → high):

`Eligible` < `NeedsReview` < `NotEligible` < `NoCredit` < `PendingFinalGrade`

| Rule | Source | Effect |
|---|---|---|
| Remedial / non-credit course | parser course kind | `NoCredit` |
| Transferred-in or exam credit (AP/IB/CLEP) | parser course kind | `NeedsReview` |
| Minimum grade `C` (`grade.minimum`) | `GradeAssessor` | below → `NotEligible`; in progress/ungraded → `PendingFinalGrade`; audit → `NoCredit`; pass/fail or unmapped scale → `NeedsReview` |
| Credit conversion (semester 1/1, quarter 2/3, trimester 2/3 *unconfirmed*; truncate) | `CreditConverter`, `CalendarInference` | unconfirmed ratio → `NeedsReview` |
| One-year deadline from start term (`deadline.months`; term start dates are assumptions) | `DeadlinePolicy` | passed → `NotEligible`; reminders at 60/30/7 days |
| BU Hub note | `hub.note` | appended to student emails for every transferred course |

`NotEligible` outcomes are **still shown to an evaluator to confirm** (`EvaluatorConfirms`).

`ProgramRules.Evaluate` looks at the *whole case* because caps and residency count courses together:

| Flag | Rule | Severity |
|---|---|---|
| `BuOnlyCourse` | Catalog `requirement_type` contains `BU only` (Group C, data-driven) | Block |
| `CapReached` / `CapExceeded` | Economics: at most 4 courses at 200-level+ transferred after matriculation | Warn / Block |
| `ResidencyCheck` / `ResidencyBreach` | Biology: ≥5 BI courses beyond BI 107/108 must be taken at BU (inactive until `beyond_intro_total` is set) | Info / Block |
| `CreditMismatch` | Transferred credits below the BU course's credits | Warn |

*Block* = the mapping cannot stand (may still be elective; an evaluator confirms). *Warn* = an evaluator must look.

## 9. Course matching: retrieve, compare, verify

```
student syllabus text ─► CandidateRetriever (BM25 over BU syllabi, BU-only courses excluded)
                              │  top-K, min score 25; workbook hints always added
                              ▼
                    ClaudeCourseMatcher (Claude, forced tool call with the JSON schema, prompt-cached)
                              │  per candidate: quoted overlaps, gaps, level check, coverage, verdict
                              ▼
                    MatchValidator  ← the gate
                              │  • only offered course codes
                              │  • every quote must really appear (in order, ≤8 foreign words between) in BOTH syllabi, else dropped
                              │  • "equivalent" needs ≥ MinEvidence verified overlaps, ≥ MinCoverage, model verdict = equivalent, enough credits
                              │  • otherwise downgraded to elective (no forced matches), with reasons
                              │  • injection wording in the syllabus → confidence forced Low and flagged
                              ▼
                    MatchDecision (kind, chosen course, confidence band, evidence) ─► course_matches / match_cache
```

If nothing in the BU catalogue resembles the course (top BM25 score under 25), **no model call is made** and no match is forced. The result is a recommendation, never a decision.

## 10. Evaluator decision protocol

1. **Packet** (`PacketStage`) is emailed to each department's evaluator. Its subject carries a token `DEC-<packet id>.<version>.<16 hex>` — an HMAC-SHA256 over `caseId | packetId | version | evaluatorEmail` keyed by `Decision:HmacKey` ([`decision_token`](../transfer_agent/domain/decisions/decision_token.py)). A reply that was forwarded, edited, moved to another case, or answers an older packet version fails verification (constant-time compare).
2. **Reply** is routed by R3 (token valid + sender on allowlist). `ReplyParser` reads decision lines by regex; `ClaudeDecisionInterpreter` is used only when there are no parseable lines.
3. **Read-back**: proposed decisions are saved as `PROPOSED`, checked against the packet and BU catalogue, and echoed back to the evaluator. Corrections replace single lines.
4. **`CONFIRM`** makes them final: courses become `APPROVED` / `ELECTIVE` / `DENIED`; an approval is stored as a reusable BU decision (the next student with the same course skips straight through); questions to the student are forwarded (`InfoAnswerStage`); when nothing is left the case becomes `READY_TO_POST`.
5. A correctly signed reply to a packet that is already decided or superseded is answered with an explanation and changes nothing.

Any exception while reading an evaluator reply routes it to `98-Human-Review`. An evaluator reply is never lost.

## 11. Data model (PostgreSQL / Supabase)

The schema is in [schema.sql](../transfer_agent/data/schema/schema.sql) (PostgreSQL 15; the same file is in [supabase/schema.sql](../supabase/schema.sql) for the Supabase SQL Editor), created idempotently at startup by `SchemaMigrator`. Case-insensitive columns (ids, e-mail addresses, course codes, keys) use `citext`; Row Level Security is enabled on every table with no policies, because the app connects as the `postgres` role.

| Group | Tables |
|---|---|
| **Reference / catalog** | `institutions`, `programs`, `catalog_courses`, `equivalency_suggested`, `bu_syllabi`, `transcript_formats` |
| **People** | `students` (the roster allowed to submit), `evaluators` (one per department), `login_codes` |
| **Configuration** | `rule_settings`, `email_templates`, `status_folders` |
| **Case state** | `cases`, `case_counters`, `documents`, `courses`, `syllabus_requests`, `course_matches`, `match_cache`, `evaluator_packets`, `packet_items`, `evaluator_decisions`, `info_answers`, `equivalency_official`, `reuse_log` |
| **Notifications / posting** | `status_notifications`, `posting_batches`, `posting_items`, `packet_reminders`, `staff_alerts` |
| **Audit / safety** | `processed_messages` (idempotency + outcome), `outbound_log` (every email sent or blocked), `llm_usage` (tokens, latency, cost for the metrics page) |

Secrets are never in the database or repository. They come from the git-ignored `config.local.json` or environment variables (`Sql__ConnectionString`, `Mail__AppPassword`, `Anthropic__ApiKey`, `Decision__HmacKey`).

## 12. Web portal

Hosted in-process by `StatusWebHost` when `Web:Enabled=true`; served under `/BUCreditTransfer`.

| Route | Access | Purpose |
|---|---|---|
| `GET /health`, `/BUCreditTransfer/health` | public | Machine-readable health (DB ping); used by the pipeline smoke test |
| `GET /`, `/BUCreditTransfer` | public shell | The single page (`PortalPage`) |
| `POST …/auth/request`, `…/auth/verify`, `…/auth/logout`, `GET …/auth/me` | public | Passwordless sign-in |
| `GET …/dashboard/data`, `…/dashboard/metrics`, `…/dashboard/list` | **staff** | Case/course counts, AI metrics, drill-down lists |
| `GET …/student/data` | **student** | Only that student's own cases and courses |

**Authentication** (`AuthService`, `LoginRepository`): a one-time code is emailed to the address on file (students: `dbo.students`; staff: `admin.emails` / `staff.posting_email`). A code is single-use, valid 10 minutes, five attempts; a session lasts 8 hours (`web.login_code_minutes`, `web.session_hours`). The staff dashboard shows counts, case IDs, course codes and statuses only — never a student's name, ID or email, an evaluator, or mail content.

## 13. Security model

| Threat | Defence |
|---|---|
| Spoofed sender | SPF/DKIM/DMARC from `Authentication-Results` must pass (R2); missing = fail |
| Malware / macro files | `AttachmentPolicy`: extension blocklist checked on every dotted part (`x.pdf.exe`), RTL-override filename trick, content-type check, 15 MB cap; readable types whitelisted; quarantined files are **never written to disk**, only hash + reason |
| Forged evaluator decision | R3/R3b: allowlisted evaluator **and** HMAC token bound to case, packet, version, evaluator |
| Forged "close" | R11/R11b: `POSTED` honoured only from staff addresses |
| Cross-student access | Case tag must be owned by sender (R10); portal students see only their own cases |
| Prompt injection | Prompts mark documents as untrusted data; `MatchValidator` flags instruction-like wording and lowers confidence; model output is schema-bound and verified by code |
| Hallucinated matches | Only offered courses allowed; every evidence quote string-verified in both documents |
| Mail loops / spam | R1 drops auto-mail and own messages; `OutboundRules` blocks sending to own mailbox or machine addresses (`no-reply`, `mailer-daemon`, `bounce`); optional per-recipient rate limit (currently off) |
| Duplicate processing | Message claim in `processed_messages`; file hashes dedupe attachments |

## 14. Reliability and observability

- **Failure handling:** a failing stage never drops the email. Intake review failure leaves the case in `INTAKE` for retry; matching failure is retried by the sweep; reply-processing failures go to `98-Human-Review`.
- **Sweeps** in `ReminderLoop` re-drive anything stuck (§4); `StatusBoard` re-files emails when status changes without new mail.
- **Audit:** `outbound_log` records every send *and* every blocked send; `processed_messages` records the route and outcome of every inbound message; `91-Outbound-Log` holds copies in Gmail.
- **Metrics:** `llm_usage` + `MetricsRepository`/`MetricsReport` feed the dashboard and `--metrics` (tokens, cached tokens, latency, cost).
- **Loop health:** `LoopHealth` tracks the mail loop for `/health`.

## 15. Testing strategy

| Level | Where | Needs |
|---|---|---|
| Unit | `tests/domain` (routing, rules, parsing validation, matching validation, tokens, reply parsing, status/posting wording, syllabus matching), `tests/agents` (PDF text, multi-column, transcript formats) | Nothing external |
| End-to-end checks | `--intake-test`, `--alerts-test`, `--auth-test`, `--idempotency`/loop-guard tools | Supabase database, stand-in mailbox (nothing sent) |
| Model evaluations | `--parse-test`, `--content-test`, `--format-test`, `--rules-demo`, match/pipeline evals against `data/synthetic/` with `Case_*_expected.json` | Claude |
| Full demo | `--demo` → `docs/reports/Demo_Run_Report.md` | Supabase database + model, temporary data |

Unit tests run with `python -m pytest` and need no database, mail or network; integration and live-model checks run on a developer machine.

## 16. Extending the system

| To… | Change |
|---|---|
| Tune a rule or number | Edit the row in `dbo.rule_settings` (set `confirmed = 1` once verified). No deploy. |
| Add/alter an email | Edit `dbo.email_templates` (subject/text/HTML templates rendered by `TemplateRenderer`). |
| Add a department evaluator or student | Insert into `dbo.evaluators` / `dbo.students`. |
| Add a program-specific rule | Add a `ProgramFlagKind` and logic in `ProgramRules`, settings in `RulesConfig` / `rule_settings`, tests in `ProgramRulesTests`. |
| Add a routing rule | Add facts to `InboundFacts`, a branch in `Router` (order matters), a `RouteAction` handler in `MessageProcessor`, tests in `RouterTests`. |
| Add a new transcript layout | Usually nothing: `FormatMatcher`/`FormatMemory` learn it. Add a generator in `tools/SeedData` and a test for regression. |
| Build the `NewInstitution` agent | Remove `RouteAction.NewInstitution` from `MessageProcessor.NotBuilt` and implement its case. |
| Swap the model | Change `Anthropic:Model` in `appsettings.json`; prompts are versioned (`match-1`) so cached/evaluated results stay attributable. |
| Swap mail provider | Implement `IMailGateway`. |

## 17. Known limitations

- **Single mailbox reader** (no distributed locking).
- **Local file store** (`LocalFileStore`) under `Storage:Root`; files live on local disk, so back up that folder together with the database.
- **Assumptions awaiting BU confirmation** (`confirmed = 0`): trimester ratio, term start dates, Biology `beyond_intro_total`.
- **`NewInstitution` agent** is not built; such mail waits in the inbox.
- **Per-recipient send rate limit** is disabled (`MaxPerRecipientPerHour = 0`).
- All data is synthetic; no production roster or real student records are included.
