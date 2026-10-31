# Demo run: Case A and Case A2

Run on 2026-10-30 05:30 with the real gpt-4o model and the real database; the mailbox is a recording stand-in and the people are scripted (the student replies at once, the BU faculty decide at once, staff post at once). **Human waiting time is therefore zero here**; what is measured is the system's own work.

Total wall-clock time: **57 s** (Case A 40 s, Case A2 18 s). Emails sent: 26.

## Timeline

| Step | Seconds | Emails sent in this step |
|---|---|---|
| A : the student emails her transcripts | 10.6 | student A: [BU-TC-2026-0086] Transfer credit evaluation<br>student A: [BU-TC-2026-0086] Transfer credit evaluation |
| A : the student sends the syllabi | 18.6 | student A: [BU-TC-2026-0086] Transfer credit evaluation<br>evaluator CS: [BU-TC-2026-0086][DEC-110.1.5750b4821e9ae6f1] Decision needed: Jordan A. Lee, Computer Scienc...<br>evaluator Bio: [BU-TC-2026-0086][DEC-111.1.09276deb95f31588] Decision needed: Jordan A. Lee, Biology (1 course) |
| the Computer Science evaluator answers C1, C2 | 1.4 | evaluator CS: Re: [BU-TC-2026-0086][DEC-110.1.5750b4821e9ae6f1] Decision needed: Jordan A. Lee, Computer Sc... |
| the Computer Science evaluator confirms | 2.5 | student A: [BU-TC-2026-0086] Transfer credit evaluation<br>evaluator CS: Re: [BU-TC-2026-0086][DEC-110.1.5750b4821e9ae6f1] Decision needed: Jordan A. Lee, Computer Sc... |
| the Biology evaluator answers C1 | 1.0 | evaluator Bio: Re: [BU-TC-2026-0086][DEC-111.1.09276deb95f31588] Decision needed: Jordan A. Lee, Biology (1 ... |
| the Biology evaluator confirms | 2.1 | student A: [BU-TC-2026-0086] Transfer credit evaluation<br>evaluator Bio: Re: [BU-TC-2026-0086][DEC-111.1.09276deb95f31588] Decision needed: Jordan A. Lee, Biology (1 ... |
| A : the posting-ready list goes to staff | 0.0 | posting list with 6 course(s) of 1 case(s) sent to demo-700da0d6-staff@test.invalid |
| A : staff post the credit and reply POSTED | 1.0 | student A: [BU-TC-2026-0086] Transfer credit evaluation |
| A2: the student emails her transcripts | 8.3 | student A2: [BU-TC-2026-0087] Transfer credit evaluation<br>student A2: [BU-TC-2026-0087] Transfer credit evaluation |
| A2: the student sends the syllabi | 3.9 | student A2: [BU-TC-2026-0087] Transfer credit evaluation<br>evaluator Bio: [BU-TC-2026-0087][DEC-112.1.371a0c62abe0a373] Decision needed: Jordan A. Lee, Biology (1 course)<br>evaluator CS: [BU-TC-2026-0087][DEC-113.1.7548ad3409e88fa9] Decision needed: Jordan A. Lee, Computer Scienc... |
| the Biology evaluator answers C1 | 0.7 | evaluator Bio: Re: [BU-TC-2026-0087][DEC-112.1.371a0c62abe0a373] Decision needed: Jordan A. Lee, Biology (1 ... |
| the Biology evaluator confirms | 1.3 | student A2: [BU-TC-2026-0087] Transfer credit evaluation<br>evaluator Bio: Re: [BU-TC-2026-0087][DEC-112.1.371a0c62abe0a373] Decision needed: Jordan A. Lee, Biology (1 ... |
| the Computer Science evaluator answers C1 | 0.7 | evaluator CS: Re: [BU-TC-2026-0087][DEC-113.1.7548ad3409e88fa9] Decision needed: Jordan A. Lee, Computer Sc... |
| the Computer Science evaluator confirms | 1.3 | student A2: [BU-TC-2026-0087] Transfer credit evaluation<br>evaluator CS: Re: [BU-TC-2026-0087][DEC-113.1.7548ad3409e88fa9] Decision needed: Jordan A. Lee, Computer Sc... |
| A2: the posting-ready list goes to staff | 0.0 | posting list with 6 course(s) of 1 case(s) sent to demo-700da0d6-staff@test.invalid |
| A2: staff post the credit and reply POSTED | 0.6 | student A2: [BU-TC-2026-0087] Transfer credit evaluation |

## Case A versus Case A2

| | Case A (first student) | Case A2 (same courses) |
|---|---|---|
| Courses resolved by an earlier BU decision (no model, no evaluator) | 3 of 6 | 4 of 6 |
| Syllabi asked for | 3 | 2 |
| Matcher answers from the model / from the cache | 3 / 0 | 0 / 2 |
| Model calls (parse + match) | 5 | 2 |
| Tokens (input + output) | 24433 | 3976 |
| Model cost at list price (UNVERIFIED prices) | 0.0587 USD | 0.0115 USD |

Notes: transcript parsing is not cached yet (a second student's transcript is a different file), so parsing costs the same in both cases; the savings are in matching and evaluator work. An elective decision is specific to one student and is not reused; an approval is.

# Measured metrics, Case A

Cases measured: 1 (1 CLOSED); courses: 6; courses that needed a syllabus ("maybe"): 3.

## The one outcome: a course flagged "maybe" -> the student is told the decision

- Median, flagged -> student told: **27 seconds (n=3)**
- Where the time goes (median per course):
  - system, flagged -> syllabus asked: 4 seconds (n=3)
  - **waiting on the student** (asked -> syllabus received): 1 seconds (n=3)
  - system, syllabus received -> packet at the evaluator (matching included): 16 seconds (n=3)
  - **waiting on the evaluator** (packet sent -> decision confirmed): 4 seconds (n=3)
  - system, decision confirmed -> student told: 1 seconds (n=3)
- Time to first response (message picked up -> receipt sent): 1 seconds (n=1)

## Reuse and cost

- Courses resolved by an earlier BU decision (no matcher call, no evaluator): 3 of 6 (50%); model calls saved: 3
- Matcher answers: 3 from the model, 0 from the cache (cache-hit rate 0%), 0 without a call (nothing resembled the course), 0 needing a person to read the syllabus
- Model usage and cost (prices are UNVERIFIED third-party list prices in rule_settings; replace them with your Azure prices):
  | Agent | Calls | Input tokens | of which cached | Output tokens | Cost (USD) |
  |---|---|---|---|---|---|
  | match | 3 | 18064 | 17536 | 2393 | 0.0472 |
  | parse | 2 | 3271 | 2944 | 705 | 0.0115 |
  | **total** | 5 | 21335 | 20480 | 3098 | **0.0587** |
- The same calls with NO prompt-cache discount (worst case, e.g. the first run of the day): 0.0843 USD. Cached tokens are input the model service had already seen in a recent call; they are billed at the cached price.
- Per case: 0.0587 USD and 24433 tokens on average over all cases; 0.0587 USD over the cases that used the model at all.


# Measured metrics, Case A2

Cases measured: 1 (1 CLOSED); courses: 6; courses that needed a syllabus ("maybe"): 2.

## The one outcome: a course flagged "maybe" -> the student is told the decision

- Median, flagged -> student told: **10 seconds (n=2)**
- Where the time goes (median per course):
  - system, flagged -> syllabus asked: 3 seconds (n=2)
  - **waiting on the student** (asked -> syllabus received): 1 seconds (n=2)
  - system, syllabus received -> packet at the evaluator (matching included): 2 seconds (n=2)
  - **waiting on the evaluator** (packet sent -> decision confirmed): 3 seconds (n=2)
  - system, decision confirmed -> student told: 1 seconds (n=2)
- Time to first response (message picked up -> receipt sent): 1 seconds (n=1)

## Reuse and cost

- Courses resolved by an earlier BU decision (no matcher call, no evaluator): 4 of 6 (67%); model calls saved: 4
- Matcher answers: 0 from the model, 2 from the cache (cache-hit rate 100%), 0 without a call (nothing resembled the course), 0 needing a person to read the syllabus
- Model usage and cost (prices are UNVERIFIED third-party list prices in rule_settings; replace them with your Azure prices):
  | Agent | Calls | Input tokens | of which cached | Output tokens | Cost (USD) |
  |---|---|---|---|---|---|
  | parse | 2 | 3271 | 2944 | 705 | 0.0115 |
  | **total** | 2 | 3271 | 2944 | 705 | **0.0115** |
- The same calls with NO prompt-cache discount (worst case, e.g. the first run of the day): 0.0152 USD. Cached tokens are input the model service had already seen in a recent call; they are billed at the cached price.
- Per case: 0.0115 USD and 3976 tokens on average over all cases; 0.0115 USD over the cases that used the model at all.


