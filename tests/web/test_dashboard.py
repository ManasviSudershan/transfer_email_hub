from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS

from transfer_agent.data.repositories.dashboard_repository import (CaseListRow, CourseListRow, MatchResolution, OpenCaseTerm, RecentCall, UsageByModel)
from transfer_agent.data.repositories.metrics_repository import CaseUsage
from transfer_agent.web.dashboard import DashboardService, case_bucket_of, course_bucket_of
from .fakes import FakeRules, MutableClock


def dt(*a):
    return datetime(*a, tzinfo=timezone.utc)


class Repo:
    def get_cases(self):
        return [CaseListRow("TC-3", "CLOSED", dt(2026, 1, 2), dt(2026, 2, 3, 4, 5), 2),
                CaseListRow("TC-2", "WITH_EVALUATOR", dt(2026, 1, 5), dt(2026, 2, 4, 9, 30), 3),
                CaseListRow("TC-1", "INTAKE", dt(2026, 2, 1), dt(2026, 2, 1), 0)]

    def get_courses(self):
        return [CourseListRow("TC-2", "CIS 210", "Data Structures", "MATCH_PROPOSED", False),
                CourseListRow("TC-2", "MATH 151", None, "MAYBE", True),
                CourseListRow("TC-3", "PSYC 101", "Intro", "APPROVED", False),
                CourseListRow("TC-3", None, None, "MATCHED", False)]

    def get_open_case_terms(self):
        return [OpenCaseTerm("TC-1", "Spring 2024", "INTAKE"), OpenCaseTerm("TC-2", "Fall 2025", "WITH_EVALUATOR"),
                OpenCaseTerm("TC-9", "Spring 2024", "READY_TO_POST"), OpenCaseTerm("TC-8", "unknown", "INTAKE")]

    def get_match_resolution(self):
        return MatchResolution(1, 2, 1)

    def get_usage_by_model(self):
        return [UsageByModel("parse", "claude-haiku-5-5", 2, 3000, 1000, 1000, 2000.0, 3000),
                UsageByModel("match", "claude-haiku-5-5", 2, 2000, 500, 0, 1000.0, 1500),
                UsageByModel("custom", None, 0, 0, 0, 0, 0.0, 0)]

    def get_recent_calls(self, count):
        assert count == 15
        return [RecentCall(dt(2026, 2, 1, 10, 0), "TC-1", "parse", "m", 1000, 100, 0, 1500), RecentCall(dt(2026, 2, 1, 9, 0), None, "zzz", None, 10, 1, 0, None)]


class MetricsRepo:
    def get_usage_by_case(self, ids):
        assert ids is None
        return [CaseUsage("TC-1", "parse", 1, 1000, 100, 0), CaseUsage("TC-2", "parse", 1, 2000, 900, 1000), CaseUsage("TC-2", "match", 2, 2000, 500, 0)]


def snap():
    t = lambda s: NS(text=s)
    return NS(courses=4, reuse_exact=1, reuse_saved_calls=2, match_ai=3, match_cache=1, match_none=0,
              total=t("2.0 days"), receipt=t("5 min"), student_wait=t("1 day"), evaluator_wait=t("3 days"), system_to_packet=t("9 min"), system_to_tell=t("1 min"))


class Report:
    def build(self, case_ids):
        assert case_ids is None
        return snap()


def svc(**settings):
    return DashboardService(Repo(), FakeRules(**settings), Report(), MetricsRepo(), MutableClock(dt(2026, 3, 1, 12)))


def test_bucket_mapping():
    assert [case_bucket_of(s) for s in ("intake", "NEEDS_INFO", "AWAITING_SYLLABUS", "HUMAN_REVIEW", "READY_TO_POST", "CLOSED", "weird")] == \
        ["open", "open", "awaiting", "review", "decided", "posted", "review"]
    assert [course_bucket_of(s, b) for s, b in (("MAYBE", True), ("MAYBE", False), ("syllabus_received", False), ("AWAITING_SYLLABUS", False),
                                                 ("INFO_REQUESTED", False), ("MATCHED", False), ("DENIED", True), ("zz", False))] == \
        ["blocked", "notmatched", "matching", "syllabus", "suggested", "mapping", "final", "notmatched"]


def test_data():
    d = svc().data()
    assert d["generatedUtc"] == dt(2026, 3, 1, 12)
    assert d["cases"]["total"] == 3 and d["cases"]["open"] == 2 and d["cases"]["pastDeadline"] == 1
    assert {b["key"]: b["count"] for b in d["cases"]["buckets"]} == {"open": 1, "awaiting": 0, "review": 1, "decided": 0, "posted": 1}
    assert d["courses"] == {"total": 4, "decided": 2, "waiting": 2, "percentDecided": 50, "buckets": d["courses"]["buckets"]}
    assert {b["key"]: b["count"] for b in d["courses"]["buckets"]} == {"notmatched": 0, "matching": 0, "syllabus": 0, "suggested": 1, "mapping": 1, "blocked": 1, "final": 1}
    assert d["matches"] == {"equivalency": 1, "reused": 2, "newRun": 1, "total": 4, "percentWithoutAgent": 75}
    # TC-9 is decided (not counted), TC-8 has no known term date
    assert {b["key"]: b["count"] for b in d["deadlines"]} == {"dl_overdue": 1, "dl_d30": 0, "dl_d90": 0, "dl_d180": 0, "dl_dmore": 1}
    assert d["deadlines"][0]["label"] == "Overdue"


def test_lists():
    s = svc()
    l = s.list("cases", "open")
    assert l.title == "Open cases" and l.columns == ["Case", "Status", "Courses", "Opened", "Last change"]
    assert l.rows == [["TC-2", "With Evaluator", "3", "2026-01-05", "2026-02-04 09:30 UTC"], ["TC-1", "Intake", "0", "2026-02-01", "2026-02-01 00:00 UTC"]]
    assert s.list("cases", "all").title == "All cases" and len(s.list("cases", "all").rows) == 3
    assert [r[0] for r in s.list("cases", "review").rows] == ["TC-2"] and s.list("cases", "review").title == "Cases: In review"
    pd = s.list("cases", "pastdeadline")
    assert pd.title == "Open cases past their deadline" and [r[0] for r in pd.rows] == ["TC-1"]
    assert s.list("cases", "dl_dmore").title == "Open cases: More than 180 days" and [r[0] for r in s.list("cases", "dl_dmore").rows] == ["TC-2"]
    assert s.list("cases", "dl_nope") is None and s.list("cases", "nope") is None and s.list("nope", "all") is None
    w = s.list("courses", "waiting")
    assert w.title == "Courses waiting for a decision" and w.columns == ["Case", "Course", "Title", "Status"]
    assert w.rows == [["TC-2", "CIS 210", "Data Structures", "Match Proposed"], ["TC-2", "MATH 151", "", "Maybe (blocked by a program rule)"]]
    assert [r[1] for r in s.list("courses", "decided").rows] == ["PSYC 101", ""]
    assert s.list("courses", "blocked").title == "Courses: Blocked by program rule" and s.list("courses", "zzz") is None


def test_metrics_costs_and_shape():
    m = svc().metrics()
    # defaults 2.5 / 1.25 / 10 per million
    parse_cost = (Decimal(2000) * Decimal("2.5") + Decimal(1000) * Decimal("1.25") + Decimal(1000) * 10) / 1_000_000
    match_cost = (Decimal(2000) * Decimal("2.5") + Decimal(500) * 10) / 1_000_000
    t = m["totals"]
    assert t["calls"] == 4 and t["inputTokens"] == 5000 and t["cachedTokens"] == 1000 and t["outputTokens"] == 1500 and t["totalTokens"] == 6500
    assert t["costUsd"] == parse_cost + match_cost
    assert t["costUsdWithoutCache"] == (Decimal(5000) * Decimal("2.5") + Decimal(1500) * 10) / 1_000_000
    assert t["casesUsingAi"] == 2 and t["tokensPerCase"] == 3250 and t["costPerCaseUsd"] == t["costUsd"] / 2
    assert abs(t["avgSeconds"] - 1.5) < 1e-9
    assert m["prices"] == {"model": "claude-haiku-5-5", "inputPer1m": Decimal("2.5"), "cachedPer1m": Decimal("1.25"), "outputPer1m": Decimal("10"), "confirmed": False}
    assert [a["key"] for a in m["agents"]] == ["parse", "match", "custom"] or [a["key"] for a in m["agents"]][0] == "parse"
    a0 = m["agents"][0]
    assert a0["label"] == "Reading transcripts" and a0["costUsd"] == parse_cost and a0["slowestSeconds"] == 3.0 and a0["avgSeconds"] == 2.0
    assert [c["caseId"] for c in m["cases"]] == ["TC-2", "TC-1"] and m["cases"][0]["calls"] == 3 and m["cases"][0]["tokens"] == 5400
    assert m["savings"] == {"courses": 4, "byEarlierDecision": 1, "matcherFromModel": 3, "matcherFromCache": 1, "matcherNoCall": 0, "cacheHitPercent": 25, "callsAvoided": 3}
    assert m["speed"]["flaggedToTold"] == "2.0 days" and m["speed"]["systemToTell"] == "1 min" and m["speed"]["waitingOnEvaluator"] == "3 days"
    r = m["recent"]
    assert r[0]["agent"] == "Reading transcripts" and r[0]["seconds"] == 1.5 and r[1]["agent"] == "zzz" and r[1]["seconds"] == 0 and r[1]["caseId"] is None


def test_metrics_prices_from_rule_settings():
    m = svc(**{"llm.price_input_per_1m": "1.00", "llm.price_cached_per_1m": "0.10", "llm.price_output_per_1m": "bad"}).metrics()
    assert m["prices"]["inputPer1m"] == Decimal("1.00") and m["prices"]["cachedPer1m"] == Decimal("0.10") and m["prices"]["outputPer1m"] == Decimal("10")
    assert m["prices"]["confirmed"] is True      # all three rows exist and are confirmed (the value itself is not checked, as in C#)
    ok = svc(**{"llm.price_input_per_1m": "1", "llm.price_cached_per_1m": "0.1", "llm.price_output_per_1m": "5"}).metrics()
    assert ok["prices"]["confirmed"] is True


def test_metrics_json_serialisable():
    import json
    from transfer_agent.web.status_web import _default
    json.dumps(svc().metrics(), default=_default)
    json.dumps(svc().data(), default=_default)
