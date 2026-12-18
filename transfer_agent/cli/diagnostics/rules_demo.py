"""Port of RulesDemo.cs. Task 3.3 check against the database: the settings table must agree with the engine's built-in defaults, and the Case A courses are
run through the engine with the settings loaded from the database. No AI is involved, so it is free to run. Run with: --rules-demo"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from transfer_agent.domain.rules import credit_converter, deadline_policy, program_rules, rules_engine
from transfer_agent.domain.rules.program_rules import MappedCourse, ProgramFlagKind
from transfer_agent.domain.rules.rules_config import RulesConfig
from transfer_agent.domain.rules.rules_engine import CourseInput, Eligibility, StudentInput
from transfer_agent.cli.diagnostics._common import Checker, attr, exit_code, fixed, ljust, require_repo_root, rjust, up_to_two


def _dec(v: Any) -> Decimal:
    return Decimal(str(v))


def run_checks(repo: Any, catalog: Any, transcripts_dir: str | Path, student: str, start_term: str, today: date) -> bool:
    t = Checker()
    check = t.check

    rows = repo.get_all()
    cfg = repo.load()

    print(f"-- rule_settings in the database ({len(rows)} rows; confirmed = brief or BU, assumption = confirm with BU)")
    for r in rows:
        print(f"   {ljust(r.key, 26)} {ljust(r.value, 12)} {ljust('confirmed' if r.confirmed else 'ASSUMPTION', 10)} {r.source}")

    print("-- the database settings agree with the engine's defaults")
    d = RulesConfig.DEFAULT
    check(cfg.rounding == d.rounding and cfg.minimum_grade == d.minimum_grade and cfg.deadline_months == d.deadline_months
          and list(cfg.reminder_days) == list(d.reminder_days), "rounding, grade floor, deadline length and reminders")
    check(all(cfg.ratios[k] == d.ratios[k] for k in cfg.ratios), "credit ratios and their confirmed flags")
    check(all(cfg.term_starts[k] == d.term_starts[k] for k in cfg.term_starts) and cfg.hub_note == d.hub_note, "term start dates and the Hub note")
    p, dp = cfg.programs, d.programs
    check(p == dp or (p.bu_only_marker == dp.bu_only_marker and p.economics_upper_transfer_max == dp.economics_upper_transfer_max
                      and p.economics_upper_level_from == dp.economics_upper_level_from and p.biology_beyond_intro_min_at_bu == dp.biology_beyond_intro_min_at_bu
                      and list(p.biology_intro_courses) == list(dp.biology_intro_courses) and p.biology_beyond_intro_total == dp.biology_beyond_intro_total),
          "program rule settings (Group C marker, Economics cap, Biology residency)")
    check(credit_converter.convert(Decimal(4), "quarter", cfg).bu_credits == Decimal("2.66"), "with the database settings, 4 quarter credits = 2.66 BU credits")

    print(f"-- Case A courses for {student} (start term {start_term}, today {today:%Y-%m-%d})")
    key = json.loads((Path(transcripts_dir) / "Case_A_expected.json").read_text(encoding="utf-8"))
    results = []
    for school in key:
        calendar = school["calendar"]
        for term in school["terms"]:
            for c in term["courses"]:
                code, grade, credits = c["code"], c["grade"], _dec(c["credits"])
                res = rules_engine.evaluate(CourseInput(code, c["title"], credits, credits, grade, None, calendar), StudentInput(start_term), today, cfg)
                results.append((code, calendar, grade, res))
                bu = fixed(res.bu_credits, 2) if res.bu_credits is not None else "-"
                print(f"   {ljust(code, 10)} {ljust(calendar, 9)} {rjust(up_to_two(credits), 4)} cr  grade {ljust(grade, 3)} -> {ljust(res.eligibility.name, 10)} BU credits {rjust(bu, 5)}")
    check(len(results) == 6 and all(r[3].eligibility == Eligibility.Eligible for r in results), "all six Case A courses are eligible",
          ", ".join(r[3].eligibility.name for r in results))
    check(all(r[3].bu_credits == Decimal(4) for r in results if r[1] == "semester"), "the five semester courses keep their 4 credits")
    quarter = [r for r in results if r[1] == "quarter"]
    if len(quarter) != 1:
        raise RuntimeError("Sequence contains no matching element" if not quarter else "Sequence contains more than one matching element")
    harbor = quarter[0]
    check(harbor[3].bu_credits == Decimal("2.66"), "Harbor CS 12: 4 quarter credits become 2.66 BU credits (case A6)")
    print(f"   the student is told: {next(x for x in harbor[3].reasons if 'two-thirds' in x)}")
    print(f"   and: {harbor[3].notes[0]}")

    print("-- what-ifs")
    for label, grade, calendar, earned in (("a C-", "C-", "semester", Decimal(4)), ("pass/fail", "P", "semester", Decimal(4)), ("in progress", "PR", "semester", Decimal(0)),
                                           ("unknown calendar", "A", "unknown", Decimal(4)), ("German scale", "1,7", "semester", Decimal(6))):
        r = rules_engine.evaluate(CourseInput("X 100", "Example", Decimal(4), earned, grade, None, calendar), StudentInput(start_term), today, cfg)
        print(f"   {ljust(label, 18)} -> {ljust(r.eligibility.name, 18)} {r.reasons[0]}")

    # ---- program rules against the real BU catalog in the database ----
    catalog_rows = catalog.get_bu_catalog()

    def bu(code: str):
        found = [c for c in catalog_rows if c.code == code]
        if len(found) != 1:
            raise RuntimeError("Sequence contains no matching element" if not found else "Sequence contains more than one matching element")
        return found[0]

    print(f"-- program rules with the BU catalog from the database ({len(catalog_rows)} courses)")
    marker = cfg.programs.bu_only_marker.lower()
    check(sum(1 for c in catalog_rows if c.requirement_type is not None and marker in c.requirement_type.lower()) == 3,
          "the catalog marks exactly three BU-only courses (CS 320, 332, 350)",
          ", ".join(c.code for c in catalog_rows if c.requirement_type is not None and "BU only" in c.requirement_type))

    jordan = [MappedCourse("MATH 151", bu("CAS MA 123"), Decimal(4)), MappedCourse("ECON 201", bu("CAS EC 101"), Decimal(4)),
              MappedCourse("PSYC 101", bu("CAS PS 101"), Decimal(4)), MappedCourse("CIS 210", bu("CAS CS 112"), Decimal(4)),
              MappedCourse("BIOL 220", bu("CAS BI 203"), Decimal(4)), MappedCourse("Harbor CS 12", bu("CAS CS 111"), Decimal("2.66"))]
    jordan_flags = program_rules.evaluate("Computer Science", jordan, cfg)
    for f in jordan_flags.flags:
        print(f"   [{f.severity.name}] {f.transfer_code} -> {f.bu_code}: {f.message}")
    check(len(jordan_flags.flags) == 1 and jordan_flags.flags[0].kind == ProgramFlagKind.CreditMismatch and jordan_flags.flags[0].transfer_code == "Harbor CS 12",
          "Jordan (Computer Science): only the quarter course is flagged, for 2.66 against CS 111's 4 credits (an evaluator decides, case A6)")

    group_c = program_rules.evaluate("Computer Science", [MappedCourse("NEU CS 4400", bu("CAS CS 320"), Decimal(4)), MappedCourse("NEU CS 3800", bu("CAS CS 332"), Decimal(4)),
                                                            MappedCourse("NEU CS 2510", bu("CAS CS 112"), Decimal(4))], cfg)
    check(group_c.blocks("NEU CS 4400", "CAS CS 320") and group_c.blocks("NEU CS 3800", "CAS CS 332") and not group_c.blocks("NEU CS 2510", "CAS CS 112"),
          "Group C: CS 320 and CS 332 are blocked, CS 112 is not")

    econ = program_rules.evaluate("Economics", [MappedCourse("A", bu("CAS EC 201"), Decimal(4)), MappedCourse("B", bu("CAS EC 202"), Decimal(4)),
                                                  MappedCourse("C", bu("CAS EC 203"), Decimal(4)), MappedCourse("D", bu("CAS EC 204"), Decimal(4)),
                                                  MappedCourse("E", bu("CAS EC 204"), Decimal(4))], cfg)
    check(sum(1 for f in econ.flags if f.kind == ProgramFlagKind.CapExceeded) == 1 and any(f.kind == ProgramFlagKind.CapReached and f.transfer_code == "D" for f in econ.flags),
          "Economics: the fourth 200+ course reaches the limit, the fifth is warned about")

    bio = program_rules.evaluate("Biology", [MappedCourse("A", bu("CAS BI 107"), Decimal(4)), MappedCourse("B", bu("CAS BI 203"), Decimal(4)),
                                               MappedCourse("C", bu("CAS BI 206"), Decimal(4))], cfg)
    check(sum(1 for f in bio.flags if f.kind == ProgramFlagKind.ResidencyCheck) == 2 and not bio.for_("A", "CAS BI 107"),
          "Biology: BI 203 and BI 206 trigger a residency check, the intro course BI 107 does not")

    deadline = deadline_policy.status(start_term, today, cfg)
    approx = ", approximate: term start date is an assumption" if deadline is not None and deadline.approximate else ""
    print(f"-- deadline for start term {start_term}: {deadline.deadline:%Y-%m-%d} ({deadline.days_remaining} days left{approx}); "
          f"reminders {', '.join(x.strftime('%Y-%m-%d') for x in deadline.reminder_dates)}")

    print("ALL PASS" if t.failures == 0 else f"{t.failures} FAILED")
    return t.failures == 0


def run(container: Any, args: list[str]) -> int:
    attr(container, "schema_migrator").apply()
    root = require_repo_root()
    if root is None:
        return 0
    ok = run_checks(attr(container, "rules_config_repository"), attr(container, "catalog_repository"), root / "data" / "synthetic" / "transcripts",
                    "Jordan Lee", "Fall 2026", date.today())
    return exit_code(ok)
