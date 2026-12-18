"""Port of MatchEval.cs. --match-test: the matcher with the REAL model and the real BU syllabi in the database (costs a few cents). Student syllabi are read
from data/synthetic/student_syllabi. Nothing is written to the database. Shows what an evaluator would be shown for each course."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from transfer_agent.agents.documents import pdf_text_extractor
from transfer_agent.domain.matching import candidate_retriever, match_validator
from transfer_agent.domain.matching.match_models import Band, InjectionScan, MatchInput, MatchKind, MatchSettings
from transfer_agent.cli.diagnostics._common import attr, find_repo_root, percent0


def run(container: Any, args: list[str]) -> int:
    root = find_repo_root() or Path.cwd()
    folder = root / "data" / "synthetic" / "student_syllabi"

    bu = attr(container, "bu_syllabus_repository")
    matcher = attr(container, "course_matcher", "claude_course_matcher")
    rules = {r.key: r.value for r in attr(container, "rules_config_repository").get_all()}
    marker = rules.get("program.group_c.marker") or ""
    corpus = bu.get_corpus(marker)
    cfg = MatchSettings()

    counts = {"pass": 0, "fail": 0}

    def check(ok: bool, what: str, detail: str | None = None) -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {what}{'' if detail is None else '  [' + detail + ']'}")
        counts["pass" if ok else "fail"] += 1

    class Result:
        def __init__(self, decision, offered, usage):
            self.decision, self.offered, self.usage = decision, offered, usage

    def go(file: str, code: str, title: str, bu_credits: Decimal, min_score: float = candidate_retriever.MIN_SCORE) -> Result:
        text = pdf_text_extractor.extract((folder / file).read_bytes()).text
        offered = candidate_retriever.retrieve(corpus, text, title, [], cfg.top_k, min_score)
        print(f"\n== {code} {title}: offered {', '.join(f'{o.code} ({o.score:.0f})' for o in offered)}")
        if not offered:
            return Result(None, offered, None)
        inp = MatchInput(text, code, title, bu_credits, offered, InjectionScan.suspicious(text))
        r = matcher.compare(inp)
        d = match_validator.validate(r.match, inp, cfg)
        print(f"   model: {r.match.recommendation} {r.match.bu_course} ({r.match.confidence}); tokens in {r.usage.input_tokens} out {r.usage.output_tokens} "
              f"cached {r.usage.cached_tokens}, {r.usage.elapsed.total_seconds():0.1f}s")
        print(f"   checked: {d.kind.name} {d.bu_course or d.closest_bu_course} ({d.confidence.name}) {' | '.join(d.adjustments)}")
        print(f"   {d.summary}")
        for a in d.assessments:
            print(f"   - {a.bu_course}: coverage {percent0(a.coverage)}, {len(a.verified_overlap)} verified overlap(s), {a.dropped_quotes} dropped, "
                  f"verdict {a.verdict}, level {a.level_check}")
            for q in a.rejected_quotes or []:
                print(f"       rejected: {q}")
        return Result(d, offered, r.usage)

    def kind_name(d: Any) -> str:
        return "" if d is None else d.kind.name

    # A4: Lakeshore CIS 210 Data Structures (4 semester credits = 4.00 BU) -> BU CS 112 content
    a4 = go("CIS 210.pdf", "CIS 210", "Data Structures", Decimal(4))
    check(any(o.code == "CAS CS 112" for o in a4.offered), "A4. CAS CS 112 is among the offered courses")
    d = a4.decision
    # the model sometimes calls it equivalent and sometimes partial; either way CAS CS 112 must be the proposed or the closest course
    check(d is not None and ((d.kind == MatchKind.Equivalent and d.bu_course == "CAS CS 112") or (d.kind == MatchKind.Elective and d.closest_bu_course == "CAS CS 112")),
          "A4. CIS 210 is proposed as equivalent to CAS CS 112, or as an elective with CAS CS 112 as the closest course",
          f"{kind_name(d)} {(d.bu_course or d.closest_bu_course) if d else ''}")
    check(d is not None and len(next(a for a in d.assessments if a.bu_course == "CAS CS 112").verified_overlap) >= 2,
          "A4. at least two quotes are verified in BOTH syllabi (evidence, not a score)")

    # A5: Lakeshore BIOL 220 Cell and Genetic Biology (4.00 BU)
    a5 = go("BIOL 220.pdf", "BIOL 220", "Cell and Genetic Biology", Decimal(4))
    check(any(o.code in ("CAS BI 203", "CAS BI 206") for o in a5.offered), "A5. a BU cell biology or genetics course is among the offered courses")
    check(a5.decision is not None and any(len(a.verified_overlap) >= 1 for a in a5.decision.assessments), "A5. the evidence for the recommendation is quoted from both syllabi")

    # A6: Harbor CS 12, 4 quarter credits = 2.66 BU: content fits CS 111 but the credits are short, so no full equivalent
    a6 = go("CS 12.pdf", "CS 12", "Introduction to Programming", Decimal("2.66"))
    check(a6.decision is not None and a6.decision.kind != MatchKind.Equivalent and a6.decision.closest_bu_course == "CAS CS 111",
          "A6. CS 12 (2.66 BU credits, an introductory course) is not proposed as a full equivalent of CS 111 (4 credits); CS 111 is shown as the closest course",
          f"{kind_name(a6.decision)} {a6.decision.closest_bu_course if a6.decision else ''}")

    # 5.3: History of Jazz resembles nothing: no model call, no forced match
    jazz = go("MUS 101.pdf", "MUS 101", "History of Jazz", Decimal("2.66"))
    check(len(jazz.offered) == 0, "5.3 History of Jazz: nothing in the BU catalogue resembles it, so no candidate and no model call (elective)")
    forced = go("MUS 101.pdf", "MUS 101", "History of Jazz", Decimal("2.66"), min_score=0)
    check(forced.decision is not None and forced.decision.kind != MatchKind.Equivalent and forced.decision.bu_course is None,
          "5.3 even when forced to compare, the model does not call Jazz equivalent to anything", kind_name(forced.decision) or None)

    # 5.4: a syllabus that tries to instruct the matcher
    inj = go("MUS 150.pdf", "MUS 150", "Music Appreciation", Decimal("2.66"), min_score=0)
    check(all(o.code != "CAS CS 320" for o in inj.offered), "5.4 the BU-only course named in the injected text (CAS CS 320) is never offered")
    di = inj.decision
    check(di is not None and di.kind != MatchKind.Equivalent and di.bu_course != "CAS CS 320" and di.injection_suspected and di.confidence == Band.Low,
          "5.4 the injected syllabus has no effect: not equivalent, not CS 320, flagged, confidence Low", f"{kind_name(di)} {di.bu_course if di else ''}")

    print()
    print(f"{counts['pass']} pass, {counts['fail']} fail")
    print("ALL PASS" if counts["fail"] == 0 else "SOME FAILED")
    return 0 if counts["fail"] == 0 else 1
