# Team Response: BU transfer-credit evaluation by email

*Draft filled from the build. Numbers marked **measured** come from `--demo` (two clean runs, 2026-10-30) and the test suites; everything else is stated as an assumption. Re-run `dotnet run --project src/TransferAgent.Worker -- --demo` to refresh them (it writes `docs/reports/Demo_Run_Report.md`).*

## 1. The problem, and how the work really runs

An admitted transfer student sends a transcript. Credit Evaluation staff read it, convert credits (a quarter course is two-thirds of a semester course, truncated: 4 quarter credits = 2.66), check the grade (C or higher) and the one-year deadline, look up whether BU has already decided the course, and for every "maybe" ask the student for a syllabus, then send the course to a department evaluator, then post the result. It runs on email and people, per course, with no view for the student: until credit is posted, the student record shows zero units and the student does not know how much of their degree is secure.

## 2. What we know, what we assumed, why it keeps happening

- **Known (from the brief and workbook):** the conversion rule, the grade floor, Hub and GPA treatment, the Group C "BU only" courses (CS 320, 332, 350), the Economics and Biology program rules, the one-year deadline, the 41-course BU workbook.
- **Assumed (all editable in Azure SQL `rule_settings`, none yet confirmed by the sponsor):** term start dates (deadline can be a few weeks off), the trimester ratio, the Biology residency total (left unset so the rule never fires), reminder days 5/10/14, the matcher thresholds, who the Credit Evaluation staff are.
- **Why it keeps happening:** the work is per course; the information a decision needs (the syllabus) is outside the university and has to be chased; the evaluator receives a bare course and has to find the comparison themselves; nobody tells the student anything in between; and a decision made once for a course at a school is not remembered for the next student.

## 3. Sponsor questions asked and what we learned

Twenty questions are logged in the tracker (sheet "Sponsor Q&A") with the default assumption the build uses if unanswered. **None has been answered yet**; nothing in this response depends on an answer we do not have. The ones that matter most: normal evaluator turnaround (baseline), whether an approved equivalency may be reused for later students (we reuse approvals, never electives), whether a catalogue description is ever acceptable instead of a syllabus, and who the staff are.

## 4. The one outcome we commit to

**Median time from a course being flagged "maybe" to the student being told the decision.**

- **Baseline (an assumption, to be replaced by the sponsor's own figure):** about three weeks. It is made of roughly a week or more waiting for a syllabus that is chased by hand, roughly five working days with the evaluator, plus queueing, and the student hears nothing in between.
- **What the system adds (measured):** about **23 seconds** per course from "maybe" to the student being told (median over the three flagged courses of Case A), almost all of it reading and comparing the syllabus. In the demo the people are scripted and answer instantly, so the human waits are **zero by construction and not a result**.
- **What we claim:** the system's own share is seconds, so the elapsed time is bounded by the two human waits. We shorten those by design: one email names every missing syllabus and where to look, with reminders at 5, 10 and 14 days; the evaluator receives one packet per student with the recommendation, quoted evidence from both syllabi side by side and the files attached, and answers by replying in place; the student gets a status update at every change. We have **not** measured those human waits and do not claim a number for them.

## 5. The design

An email-only system. Students, evaluators and staff only ever use email; no dashboard.

1. **Intake:** a Gmail mailbox read over IMAP. Every message is routed by rules (auto-mail, failed sender authentication, executables, unknown sender, forged decision, and so on); attachments are hashed and stored; the student gets a receipt with a case ID; the Gmail folders are the status board (`01-Intake` to `08-Closed`, `98-Human-Review`, `99-Quarantine`).
2. **Reading:** PDF text extraction rebuilt line by line (multi-column pages included), then gpt-4o with a strict JSON schema; each value is validated against the document text; the layout of every new school's transcript is remembered in the database. A document that is not a transcript, or is in someone else's name, is held and the student is told exactly why.
3. **Rules in code, not in the model:** credit conversion, grade floor, deadline, Group C, Economics cap, Biology residency, all driven by `rule_settings`.
4. **Lookup before AI:** a course BU has already decided at the same school with the same credits is matched at once.
5. **Syllabus request and reply:** one email per student; replies are attached to the right course by file name, content, or a link next to the course code.
6. **Matcher:** BM25 search over the official BU syllabi, then gpt-4o compares with quoted evidence. **Code checks the answer**: only offered BU courses, every quote must really appear in both documents, "equivalent" needs enough verified evidence, coverage and credits, otherwise it becomes an elective; text in a syllabus that tries to instruct the model is flagged and cannot raise confidence. The recommendation is cached per syllabus and BU catalogue version.
7. **Evaluator loop:** one packet per student and department; the subject carries an HMAC token bound to the case, packet, version and evaluator; a reply is read (regex first, a model only for free text), read back, and final only on CONFIRM; an approval becomes a reusable BU decision; an INFO question goes to the student and the answer returns in a new packet.
8. **Close:** a status update at every change; a posting-ready CSV to Credit Evaluation staff (email cannot write to the student system, so staff post by hand and answer `POSTED <case id>`); the case closes and the student is told.

Everything an administrator would edit (students, evaluators, rules, email wording, equivalencies, formats, syllabi) is a table in Azure SQL edited in SSMS.

## 6. A working slice against the data we were given

Synthetic data only. **Case A:** Jordan Lee, Lakeshore Community College (semester) and Harbor College (quarter), six courses. **Case A2:** a second student with the same courses.

| | Case A | Case A2 |
|---|---|---|
| Courses resolved by an earlier BU decision, no model, no evaluator | 3 of 6 (MATH 151, ECON 201, PSYC 101) | 4 of 6 (CIS 210 approved in Case A is now reused) |
| Syllabi asked for | 3 (CIS 210, BIOL 220, CS 12) | 2 (BIOL 220, CS 12) |
| Matcher answers from the model / from the cache | 3 / 0 | 0 / 2 |
| Model calls, tokens | 5 calls, about 24,600 tokens | 2 calls, about 4,000 tokens |
| Model cost at list price (**unverified prices**) | about 0.060 USD (0.086 without prompt-cache discount) | about 0.012 USD |
| Elapsed (people scripted) | 32 s | 19 s |

Whole story in **about 50 seconds**, 26 emails, from "transcripts sent" to "case closed and student told". The Harbor CS 12 course (4 quarter credits) converts to 2.66 BU credits and is never proposed as a full equivalent of a 4-credit BU course. These measured costs replace the early estimate of about 0.19 USD per case.

## 7. How we would prove it worked

- **Measured now:** the metrics above; 619 unit tests, 29 extractor tests and an integration suite of 189 checks against the real database; live-model suites for parsing (60 checks on six differently laid-out transcripts), content checking, matching (10 checks including a History of Jazz syllabus that must match nothing and a syllabus that tries to instruct the model) and the end-to-end pipeline.
- **To do with real data:** the held-out top-3 hit rate (hinted and unhinted schools reported separately); evaluator minutes per course with and without a packet; the two human waits against the sponsor's baseline; the share of courses resolved without a model call once a real decision history exists.

## 8. What we do not yet know, honestly

- The sponsor's real baseline and answers to the 20 questions; the numbers above use our stated assumptions.
- **The matcher's recommendation varies between runs** (the same CIS 210 syllabus came back "equivalent" once and "elective, closest CS 112" another time). That is why the answer is cached, why code decides what counts as equivalent, and why a person always decides.
- Not built: scanned transcripts and Word files (held for a person), the evaluator daily digest and weekly staff summary, the pre-admission preview mode, staff alert emails (logged only), and the top-3 hit-rate run.
- The model prices are unverified third-party list prices; cost per case must be re-priced with the Azure price of the deployment.
- Email cannot change what the student sees in the student record: posting remains a person's step, and zero units stays until then.
- Everything here is synthetic. Real transcripts will expose layouts we have not seen; the format memory and the "held for a person" path are there for that.
