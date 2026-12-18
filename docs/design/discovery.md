# Discovery: Smarter Transfer Credit Evaluation

**FDE AI Hackathon 5.0, Problem 1** · Sponsor: Boston University, Credit Evaluation and academic departments

This document records what we learned before and while building: the problem, who it affects, what the solution must do, and where we drew the line. The design itself is in [design/Email_Transfer_Credit_Solution.md](design/Email_Transfer_Credit_Solution.md). The measured results are in [reports/Team_Response.md](reports/Team_Response.md).

---

## 1. The problem

Boston University admits more than 800 transfer students a year. Every course a student took elsewhere has to be matched to BU, reviewed and posted to their record. This is how it runs today, as the sponsor described it:

| # | Step | Who | Tools and data |
|---|---|---|---|
| 1 | Self-check: the student previews likely equivalencies | Student | Transferology |
| 2 | After admission, the student submits official transcripts from every college attended | Student | Transcripts |
| 3 | Each course is checked against the equivalency database | Credit Evaluation | Equivalency database |
| 4 | If the course was evaluated before, the existing equivalency is applied | Credit Evaluation | Equivalency database |
| 5 | If not, the course is a "maybe" and the student must send a syllabus | Student | Syllabus |
| 6 | A department evaluator compares the syllabus and decides: a BU course, elective credit, or no credit | Department evaluator | Syllabus, BU course descriptions, outcomes, credit hours |
| 7 | The result is posted in MyBU Student with grade "T"; until then the course shows zero units | Credit Evaluation | MyBU Student |

### Where it breaks

- **Students can't see anything.** A course sits at zero units with no explanation. Students don't know which syllabi to find or how much of their degree is secure until late in the process.
- **Students chase syllabi blindly.** They are asked for documents, often from years ago, without a clear list of which ones are needed.
- **Evaluators repeat the same manual work.** Syllabi are reviewed one by one. For each one, the evaluator finds the comparable BU course and compares descriptions, outcomes and credit hours by hand.
- **Decisions are not reused.** A course decided for one student is evaluated again for the next student from the same school.

### Why it keeps happening

- The work is done per course.
- The information a decision needs (the syllabus) lives outside the university and has to be chased.
- The evaluator gets a bare course and has to build the comparison themselves.
- Nothing tells the student what is happening in between.

These are structural causes, so adding more staff doesn't remove them.

---

## 2. Users and stakeholders

| Who | What they need | How they use the solution |
|---|---|---|
| **Transfer student** (800+ a year) | Know what is happening to each course; send only the documents actually needed; see how much credit is secure | Email: a receipt, one list of the syllabi needed, a status update at every change. A sign-in portal shows their own courses and results. |
| **Department evaluator** (faculty) | A ready-to-decide comparison instead of a bare course; final authority over every decision | One email packet per student per department, with the AI recommendation, evidence quoted from both syllabi, and the files attached. They decide by replying (approve, elective, deny, or ask a question), and the decision is read back and confirmed before it is final. |
| **Credit Evaluation staff** | Fewer manual steps; a clear posting list; to be told when something needs a person | A posting-ready list by email, alerts for anything held for a person, mailbox folders as a status board, and a staff dashboard with the AI metrics. |
| **Academic advisors, financial aid** | Know when credit is secure | Indirectly affected. Notifications are a later option. |
| **BU (institution)** | Faster, fairer and consistent decisions; protection of student records; departments keep the final say | Rules and wording are kept as editable data, every decision has an audit trail, and nothing is posted without a confirmed human decision. |

---

## 3. Goal and the one outcome we measure

**Goal:** make transfer-credit evaluation faster, more transparent and less stressful, while academic departments keep the final decision.

**The outcome we commit to:** the median time from a course being flagged "maybe" to the student being told the decision.

- **Baseline:** about three weeks. This is our assumption until the sponsor gives a real figure.
- **Supporting measures:**
  - accuracy of reading transcripts (extraction accuracy);
  - share of courses resolved from an earlier decision with no AI call;
  - AI tokens and cost per case;
  - how often the evaluator's actual choice is among our top 3 suggestions (top-3 hit rate);
  - days a student waits with no update (target: 0).

---

## 4. Requirements

### 4.1 Functional

| ID | Requirement | Status |
|---|---|---|
| F1 | A student starts a case by emailing a transcript; they get a receipt with a case ID | Built |
| F2 | Read a transcript of any layout into courses: code, title, credits, grade, term, for every term and year. This includes in-progress, repeated and transfer rows, two-column pages and wrapped titles | Built (digital PDFs) |
| F3 | Check every extracted value against the document text; never trust the model blindly | Built |
| F4 | Confirm the document is a transcript and belongs to this student | Built |
| F5 | Apply BU's rules in code: quarter conversion, grade floor, deadline, Hub note, program rules | Built |
| F6 | Apply an earlier BU decision automatically when the same course from the same school was already decided | Built |
| F7 | Ask the student, in one email, for exactly the syllabi needed; match their replies to the right course | Built |
| F8 | Compare each syllabus with BU's catalogue and recommend: equivalent, combined, elective or no credit, with quoted evidence checked in code | Built |
| F9 | Send each department one evaluator packet per student, with a signed decision token | Built |
| F10 | Read the evaluator's reply, read it back, and make it final only after CONFIRM; an approval becomes a reusable equivalency | Built |
| F11 | Keep the student informed at every change, in plain language | Built |
| F12 | Give staff a posting-ready list; close the case when staff confirm posting | Built |
| F13 | Remind evaluators and students who have not answered, and alert staff about anything held for a person | Built |
| F14 | A web portal: staff dashboard and AI metrics; each student sees only their own courses | Built |
| F15 | Scanned transcripts, photos and Word files | Held for a person (not automated) |
| F16 | Pre-admission preview (the Transferology step) | Not in scope |

### 4.2 Business rules (from the brief)

| Rule | How it is applied |
|---|---|
| Quarter credits convert at two-thirds (4 quarter credits = 2.66) | Rules engine, truncated as in the brief; the ratio is a setting |
| C or higher earns credit; external grades don't count toward the BU GPA | Grade assessor; the minimum grade is a setting |
| Transfer courses earn no BU Hub units | A note on every transferred course |
| All credit must be transferred within one year of starting at BU | Deadline from the student's start term, with reminders |
| Academic departments make the final decision | AI only recommends. Nothing is final without an evaluator's confirmed reply |

### 4.3 Non-functional

| Area | Requirement |
|---|---|
| **Human in control** | AI reads, compares and drafts; code applies the rules; a person decides. No credit is posted without a confirmed human decision. |
| **Accuracy and grounding** | Every value the AI reads, and every quote it uses as evidence, must appear in the source document. Anything uncertain goes to a person and is never guessed. |
| **Security** | Documents are untrusted input, so the system is protected against prompt injection: schema-only AI output, delimited data, quarantine. Sender checks and signed tokens protect decisions. Attachments are restricted by type and size. |
| **Privacy** | Synthetic data only. Minimal personal data in AI prompts and logs. Secrets stay out of the code. Students see only their own records. |
| **No silent stalls** | Every course ends in a visible state. Anything held for a person triggers an email to staff with the next step. |
| **Auditability** | Every email, decision, rule outcome and AI call (tokens and cost) is recorded in Azure SQL. |
| **Configurability** | Rules, evaluators, students, email wording, folders and prices are database tables edited in SSMS, not code. |
| **Accessibility** | Every email has a plain-text part, and no information is carried by colour alone. |
| **Cost** | Earlier decisions and cached recommendations are reused before any AI call. Cost per case is measured. |

---

## 5. Scope

| In scope (built) | Out of scope / later |
|---|---|
| Email intake, transcript reading and validation, rules, equivalency lookup | Writing directly into MyBU Student (no access; staff post from the list) |
| Syllabus request and matching, AI recommendation, evaluator packets | Scanned transcripts and photos (vision/OCR path) |
| Decision capture with read-back and confirmation; reusable equivalencies | Word documents and non-English transcripts |
| Status emails, posting list, reminders, staff alerts | Credential evaluation for foreign degrees (WES/ECE-type) |
| Staff dashboard, AI metrics, student portal (one-time-code sign-in) | Pre-admission preview (Transferology step) |
| CI/CD to Azure App Service | Advisor and financial-aid notifications, appeals by email |

---

## 6. Constraints

- **Synthetic data only.** No real student records. Every student, transcript and syllabus in the repository is made up. BU and peer-catalogue data come from the supplied workbook.
- **No Microsoft Graph access.** Mail uses IMAP/SMTP on a dedicated Gmail mailbox. Moving to Exchange later means swapping the mail gateway.
- **Tech stack:** C# / .NET 8, Azure SQL, Azure OpenAI (gpt-4o), Azure App Service.
- **Data scale is smaller than the brief promised.** The workbook has 41 BU courses and about 76 courses from two other schools, not about 150 and 200. There are no real past decisions, so synthetic ones were generated.

---

## 7. Assumptions and open questions

None of these has been confirmed by the sponsor. Each has a default in the database that can be changed without code. The full list of 20 questions is in the design document, section 16. The ones that matter most:

1. **Normal evaluator turnaround today.** This sets the baseline for the outcome above.
2. **Reusing an approval for later students.** May an approved equivalency be applied automatically? We reuse approvals, never electives.
3. **Starting from an unofficial transcript.** Can a student-sent transcript start the evaluation, with credits provisional until the official one arrives?
4. **Catalogue description instead of a syllabus.** Is one ever acceptable evidence?
5. **Grade floor and rounding.** Is the floor C or C-, and does it vary by school? Is 4 × 2/3 shown as 2.66 or 2.67?
6. **Calendar when a transcript doesn't state it.** We assume semester only on strong evidence (Fall and Spring terms over three or more terms, no Winter term). Otherwise staff confirm the school's calendar once.
7. **Evaluators and staff.** Who they are and their real addresses. The demo uses test mailboxes.

---

## 8. Risks

| Risk | Mitigation |
|---|---|
| Staff rubber-stamp the AI's recommendation (automation bias) | The evaluator sees the evidence, the alternatives and what is missing. Code downgrades "equivalent" when the evidence is thin. |
| The AI's recommendation varies between runs | Recommendations are cached per syllabus and catalogue version. Code decides what counts as equivalent. A person always decides. |
| Unfamiliar transcript layouts | Layout-tolerant extraction and checks. Each school's format is remembered once confirmed. Doubtful rows are held individually while the rest of the case continues. |
| Spoofed or ambiguous approvals | Sender checks, a signed token in the subject, read-back and CONFIRM. |
| A malicious document tries to steer the AI | The AI only extracts and suggests, with schema-only output and checks. Suspicious text is flagged and cannot raise confidence. |
| Email lands in Spam or goes unanswered | Reminders, staff alerts, and a status board in the mailbox folders. |

---

## 9. Data used

| Data | Source |
|---|---|
| BU courses for the demo programs, peer-school courses and suggested matches | `data/BU_Transfer_Program_Course_Match.xlsx` (supplied workbook) |
| Transcripts and syllabi | `data/synthetic/` (generated by `tools/SeedData`) |
| Past decisions | Synthetic approved equivalencies (`--seed-equivalencies`) |
