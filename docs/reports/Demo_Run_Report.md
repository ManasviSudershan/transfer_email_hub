# Demo run: Case A and Case A2

Run on 2026-12-13 19:49 with the real gpt-4o model and the real database; the mailbox is a recording stand-in and the people are scripted (the student replies at once, the BU faculty decide at once, staff post at once). **Human waiting time is therefore zero here**; what is measured is the system's own work.

Total wall-clock time: **290 s** (Case A 210 s, Case A2 81 s). Emails sent: 26.

## Timeline

| Step | Seconds | Emails sent in this step |
|---|---|---|
| A : the student emails her transcripts | 34.8 | student A: [BU-TC-2026-0001] Transfer credit evaluation<br>student A: [BU-TC-2026-0001] Transfer credit evaluation |
| A : the student sends the syllabi | 138.8 | student A: [BU-TC-2026-0001] Transfer credit evaluation<br>evaluator CS: [BU-TC-2026-0001][DEC-1.1.3de6eddf518ffcb9] Decision needed: Jordan A. Lee, Computer Science ...<br>evaluator Bio: [BU-TC-2026-0001][DEC-2.1.a1732f9679dbf529] Decision needed: Jordan A. Lee, Biology (1 course) |
| the Computer Science evaluator answers C1, C2 | 3.8 | evaluator CS: Re: [BU-TC-2026-0001][DEC-1.1.3de6eddf518ffcb9] Decision needed: Jordan A. Lee, Computer Scie... |
| the Computer Science evaluator confirms | 9.3 | student A: [BU-TC-2026-0001] Transfer credit evaluation<br>evaluator CS: Re: [BU-TC-2026-0001][DEC-1.1.3de6eddf518ffcb9] Decision needed: Jordan A. Lee, Computer Scie... |
| the Biology evaluator answers C1 | 3.8 | evaluator Bio: Re: [BU-TC-2026-0001][DEC-2.1.a1732f9679dbf529] Decision needed: Jordan A. Lee, Biology (1 co... |
| the Biology evaluator confirms | 8.4 | student A: [BU-TC-2026-0001] Transfer credit evaluation<br>evaluator Bio: Re: [BU-TC-2026-0001][DEC-2.1.a1732f9679dbf529] Decision needed: Jordan A. Lee, Biology (1 co... |
| A : the posting-ready list goes to staff | 0.0 | posting list with 6 course(s) of 1 case(s) sent to demo-b68e8ac5-staff@test.invalid |
| A : staff post the credit and reply POSTED | 3.9 | student A: [BU-TC-2026-0001] Transfer credit evaluation |
| A2: the student emails her transcripts | 31.6 | student A2: [BU-TC-2026-0002] Transfer credit evaluation<br>student A2: [BU-TC-2026-0002] Transfer credit evaluation |
| A2: the student sends the syllabi | 15.9 | student A2: [BU-TC-2026-0002] Transfer credit evaluation<br>evaluator Bio: [BU-TC-2026-0002][DEC-3.1.369a4acf2275a2de] Decision needed: Jordan A. Lee, Biology (1 course)<br>evaluator CS: [BU-TC-2026-0002][DEC-4.1.437596df15a8422b] Decision needed: Jordan A. Lee, Computer Science ... |
| the Biology evaluator answers C1 | 3.9 | evaluator Bio: Re: [BU-TC-2026-0002][DEC-3.1.369a4acf2275a2de] Decision needed: Jordan A. Lee, Biology (1 co... |
| the Biology evaluator confirms | 8.2 | student A2: [BU-TC-2026-0002] Transfer credit evaluation<br>evaluator Bio: Re: [BU-TC-2026-0002][DEC-3.1.369a4acf2275a2de] Decision needed: Jordan A. Lee, Biology (1 co... |
| the Computer Science evaluator answers C1 | 3.8 | evaluator CS: Re: [BU-TC-2026-0002][DEC-4.1.437596df15a8422b] Decision needed: Jordan A. Lee, Computer Scie... |
| the Computer Science evaluator confirms | 8.3 | student A2: [BU-TC-2026-0002] Transfer credit evaluation<br>evaluator CS: Re: [BU-TC-2026-0002][DEC-4.1.437596df15a8422b] Decision needed: Jordan A. Lee, Computer Scie... |
| A2: the posting-ready list goes to staff | 0.0 | posting list with 6 course(s) of 1 case(s) sent to demo-b68e8ac5-staff@test.invalid |
| A2: staff post the credit and reply POSTED | 3.8 | student A2: [BU-TC-2026-0002] Transfer credit evaluation |

## Case A versus Case A2

| | Case A (first student) | Case A2 (same courses) |
|---|---|---|
| Courses resolved by an earlier BU decision (no model, no evaluator) | 3 of 6 | 4 of 6 |
| Syllabi asked for | 3 | 2 |
| Matcher answers from the model / from the cache | 3 / 0 | 0 / 2 |
| Model calls (parse + match) | 5 | 2 |
| Tokens (input + output) | 93915 | 29591 |
| Model cost at list price (UNVERIFIED prices) | 0.4662 USD | 0.0983 USD |

Notes: transcript parsing is not cached yet (a second student's transcript is a different file), so parsing costs the same in both cases; the savings are in matching and evaluator work. An elective decision is specific to one student and is not reused; an approval is.

# Measured metrics, Case A

Cases measured: 1 (1 CLOSED); courses: 6; courses that needed a syllabus ("maybe"): 3.

## The one outcome: a course flagged "maybe" -> the student is told the decision

- Median, flagged -> student told: **2.8 minutes (n=3)**
- Where the time goes (median per course):
  - system, flagged -> syllabus asked: 17 seconds (n=3)
  - **waiting on the student** (asked -> syllabus received): 6 seconds (n=3)
  - system, syllabus received -> packet at the evaluator (matching included): 2.2 minutes (n=3)
  - **waiting on the evaluator** (packet sent -> decision confirmed): 12 seconds (n=3)
  - system, decision confirmed -> student told: 6 seconds (n=3)
- Time to first response (message picked up -> receipt sent): 2 seconds (n=1)

## Reuse and cost

- Courses resolved by an earlier BU decision (no matcher call, no evaluator): 3 of 6 (50%); model calls saved: 3
- Matcher answers: 3 from the model, 0 from the cache (cache-hit rate 0%), 0 without a call (nothing resembled the course), 0 needing a person to read the syllabus
- Model usage and cost (prices are UNVERIFIED third-party list prices in rule_settings; replace them with your Azure prices):
  | Agent | Calls | Input tokens | of which cached | Output tokens | Cost (USD) |
  |---|---|---|---|---|---|
  | match | 3 | 45520 | 0 | 27624 | 0.3900 |
  | parse | 2 | 17546 | 0 | 3225 | 0.0761 |
  | **total** | 5 | 63066 | 0 | 30849 | **0.4662** |
- The same calls with NO prompt-cache discount (worst case, e.g. the first run of the day): 0.4662 USD. Cached tokens are input the model service had already seen in a recent call; they are billed at the cached price.
- Per case: 0.4662 USD and 93915 tokens on average over all cases; 0.4662 USD over the cases that used the model at all.


# Measured metrics, Case A2

Cases measured: 1 (1 CLOSED); courses: 6; courses that needed a syllabus ("maybe"): 2.

## The one outcome: a course flagged "maybe" -> the student is told the decision

- Median, flagged -> student told: **45 seconds (n=2)**
- Where the time goes (median per course):
  - system, flagged -> syllabus asked: 11 seconds (n=2)
  - **waiting on the student** (asked -> syllabus received): 4 seconds (n=2)
  - system, syllabus received -> packet at the evaluator (matching included): 9 seconds (n=2)
  - **waiting on the evaluator** (packet sent -> decision confirmed): 17 seconds (n=2)
  - system, decision confirmed -> student told: 5 seconds (n=2)
- Time to first response (message picked up -> receipt sent): 2 seconds (n=1)

## Reuse and cost

- Courses resolved by an earlier BU decision (no matcher call, no evaluator): 4 of 6 (67%); model calls saved: 4
- Matcher answers: 0 from the model, 2 from the cache (cache-hit rate 100%), 0 without a call (nothing resembled the course), 0 needing a person to read the syllabus
- Model usage and cost (prices are UNVERIFIED third-party list prices in rule_settings; replace them with your Azure prices):
  | Agent | Calls | Input tokens | of which cached | Output tokens | Cost (USD) |
  |---|---|---|---|---|---|
  | parse | 2 | 26344 | 0 | 3247 | 0.0983 |
  | **total** | 2 | 26344 | 0 | 3247 | **0.0983** |
- The same calls with NO prompt-cache discount (worst case, e.g. the first run of the day): 0.0983 USD. Cached tokens are input the model service had already seen in a recent call; they are billed at the cached price.
- Per case: 0.0983 USD and 29591 tokens on average over all cases; 0.0983 USD over the cases that used the model at all.

