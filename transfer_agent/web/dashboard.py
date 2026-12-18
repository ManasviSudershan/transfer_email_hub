"""Port of Dashboard.cs: the dashboard and the AI metrics page.

Where every case and course stands, and what the AI work behind them used and cost. Everything is read from the database on every
refresh; nothing is stored. It shows case ids, course codes, statuses and token counts only, never a student's name, id or email.
JSON key names are the camelCase names the page expects.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from transfer_agent.domain.clock import Clock
from transfer_agent.domain.rules import deadline_policy


@dataclass(frozen=True, slots=True)
class DashboardBucket:
    key: str
    label: str
    count: int


@dataclass(frozen=True, slots=True)
class DashboardList:
    title: str
    columns: list[str]
    rows: list[list[str]]


@dataclass(frozen=True, slots=True)
class _CaseBucket:
    key: str
    label: str
    statuses: tuple[str, ...]


# case status -> the five groups of the dashboard
CASE_BUCKETS = (
    _CaseBucket("open", "Open", ("INTAKE", "NEEDS_INFO")),
    _CaseBucket("awaiting", "Awaiting documents", ("AWAITING_SYLLABUS",)),
    _CaseBucket("review", "In review", ("MATCHING", "READY_FOR_EVALUATOR", "WITH_EVALUATOR", "HUMAN_REVIEW")),
    _CaseBucket("decided", "Decided", ("DECISION_RECEIVED", "READY_TO_POST")),
    _CaseBucket("posted", "Posted", ("POSTING_SENT", "CLOSED")),
)

COURSE_BUCKETS = (
    ("notmatched", "Not matched yet"), ("matching", "Matching..."), ("syllabus", "Syllabus needed"), ("suggested", "Suggested · needs review"),
    ("mapping", "Approved mapping found"), ("blocked", "Blocked by program rule"), ("final", "Final decision"),
)

DEADLINE_BUCKETS = (
    ("overdue", "Overdue"), ("d30", "Due in 30 days or less"), ("d90", "31 to 90 days"), ("d180", "91 to 180 days"), ("dmore", "More than 180 days"),
)

AGENTS = {
    "parse": ("Reading transcripts", "extracts every course, credit and grade from an uploaded transcript"),
    "match": ("Matching to BU courses", "compares a student's syllabus with the official BU syllabi and recommends a decision, quoting evidence"),
    "interpret": ("Reading evaluator replies", "turns a free-text evaluator reply into decisions when the standard format is not used"),
}


def case_bucket_of(status: str) -> str:
    s = status.upper()
    for b in CASE_BUCKETS:
        if s in b.statuses:
            return b.key
    return "review"


def course_bucket_of(status: str, blocked: bool) -> str:
    s = status.upper()
    if s == "MAYBE" and blocked:
        return "blocked"
    if s == "SYLLABUS_RECEIVED":
        return "matching"
    if s == "AWAITING_SYLLABUS":
        return "syllabus"
    if s in ("MATCH_PROPOSED", "WITH_EVALUATOR", "INFO_REQUESTED"):
        return "suggested"
    if s == "MATCHED":
        return "mapping"
    if s in ("APPROVED", "ELECTIVE", "DENIED"):
        return "final"
    return "notmatched"


def _decided(bucket: str) -> bool:
    """A course is decided once a standing decision was applied or an evaluator decided it."""
    return bucket in ("mapping", "final")


def _deadline_bucket_of(s) -> str:
    if s.passed:
        return "overdue"
    d = s.days_remaining
    return "d30" if d <= 30 else "d90" if d <= 90 else "d180" if d <= 180 else "dmore"


def _pretty(status: str) -> str:
    return status.replace("_", " ").lower().title()


def _round(x: float) -> int:
    return int(round(x))


class DashboardService:
    def __init__(self, repo, rules, metrics_report, metrics_repo, clock: Clock | None = None) -> None:
        self._repo = repo
        self._rules = rules
        self._metrics_report = metrics_report
        self._metrics_repo = metrics_repo
        self._clock = clock or Clock()

    def _open_deadlines(self) -> list[tuple[str, str]]:
        """The deadline group of every case that is still open (decided and posted cases no longer count). A case whose start term has
        no known date has no deadline."""
        config = self._rules.load()
        today = self._clock.now().date()
        result: list[tuple[str, str]] = []
        for c in self._repo.get_open_case_terms():
            if case_bucket_of(c.status) in ("decided", "posted"):
                continue
            s = deadline_policy.status(c.start_term, today, config)
            if s is not None:
                result.append((c.case_id, _deadline_bucket_of(s)))
        return result

    def data(self) -> dict[str, Any]:
        cases = self._repo.get_cases()
        courses = self._repo.get_courses()
        deadlines = self._open_deadlines()
        m = self._repo.get_match_resolution()

        case_buckets = [DashboardBucket(b.key, b.label, sum(1 for c in cases if case_bucket_of(c.status) == b.key)) for b in CASE_BUCKETS]
        course_buckets = [DashboardBucket(k, label, sum(1 for c in courses if course_bucket_of(c.status, c.blocked) == k)) for k, label in COURSE_BUCKETS]
        deadline_buckets = [DashboardBucket("dl_" + k, label, sum(1 for d in deadlines if d[1] == k)) for k, label in DEADLINE_BUCKETS]
        decided = sum(1 for c in courses if _decided(course_bucket_of(c.status, c.blocked)))
        open_ = sum(1 for c in cases if c.status.upper() != "CLOSED")
        resolved = m.equivalency + m.reused + m.new_run

        def bs(items):
            return [{"key": b.key, "label": b.label, "count": b.count} for b in items]

        return {
            "generatedUtc": self._clock.now(),
            "cases": {"total": len(cases), "open": open_, "pastDeadline": sum(1 for d in deadlines if d[1] == "overdue"), "buckets": bs(case_buckets)},
            "courses": {"total": len(courses), "decided": decided, "waiting": len(courses) - decided,
                        "percentDecided": 0 if not courses else _round(100.0 * decided / len(courses)), "buckets": bs(course_buckets)},
            "matches": {"equivalency": m.equivalency, "reused": m.reused, "newRun": m.new_run, "total": resolved,
                        "percentWithoutAgent": 0 if resolved == 0 else _round(100.0 * (m.equivalency + m.reused) / resolved)},
            "deadlines": bs(deadline_buckets),
        }

    def list(self, kind: str, bucket: str) -> DashboardList | None:
        """kind "cases": a case group key, open, all, or a deadline group (dl_...).  kind "courses": a course group key, or waiting, decided, all."""
        if kind == "cases":
            cases = list(self._repo.get_cases())
            if bucket == "all":
                pick, title = cases, "All cases"
            elif bucket == "open":
                pick, title = [c for c in cases if c.status.upper() != "CLOSED"], "Open cases"
            elif bucket == "pastdeadline" or bucket.startswith("dl_"):
                key = "overdue" if bucket == "pastdeadline" else bucket[3:]
                label = next((lb for k, lb in DEADLINE_BUCKETS if k == key), None)
                if label is None:
                    return None
                ids = {cid for cid, b in self._open_deadlines() if b == key}
                pick = [c for c in cases if c.case_id in ids]
                title = "Open cases past their deadline" if key == "overdue" else f"Open cases: {label}"
            else:
                b = next((b for b in CASE_BUCKETS if b.key == bucket), None)
                if b is None:
                    return None
                pick, title = [c for c in cases if case_bucket_of(c.status) == b.key], f"Cases: {b.label}"
            return DashboardList(title, ["Case", "Status", "Courses", "Opened", "Last change"],
                                 [[c.case_id, _pretty(c.status), str(c.courses), c.created.strftime("%Y-%m-%d"),
                                   c.updated.strftime("%Y-%m-%d %H:%M") + " UTC"] for c in pick])
        if kind == "courses":
            courses = [(c, course_bucket_of(c.status, c.blocked)) for c in self._repo.get_courses()]
            if bucket == "all":
                pick, title = courses, "All courses"
            elif bucket == "waiting":
                pick, title = [c for c in courses if not _decided(c[1])], "Courses waiting for a decision"
            elif bucket == "decided":
                pick, title = [c for c in courses if _decided(c[1])], "Courses decided"
            else:
                b = next(((k, lb) for k, lb in COURSE_BUCKETS if k == bucket), None)
                if b is None:
                    return None
                pick, title = [c for c in courses if c[1] == b[0]], f"Courses: {b[1]}"
            return DashboardList(title, ["Case", "Course", "Title", "Status"],
                                 [[r.case_id, r.code or "", r.title or "", _pretty(r.status) + (" (blocked by a program rule)" if r.blocked else "")]
                                  for r, _ in pick])
        return None

    def metrics(self) -> dict[str, Any]:
        """What the AI work used and cost. Tokens and times are exactly what the model service reported for each call; the cost is an
        ESTIMATE from the prices in rule_settings."""
        settings = {r.key: r for r in self._rules.get_all()}

        def price(key: str, fallback: Decimal) -> Decimal:
            r = settings.get(key)
            if r is None:
                return fallback
            try:
                return Decimal(str(r.value).strip().replace(",", ""))
            except (InvalidOperation, ValueError):
                return fallback

        p_in = price("llm.price_input_per_1m", Decimal("2.5"))
        p_cached = price("llm.price_cached_per_1m", Decimal("1.25"))
        p_out = price("llm.price_output_per_1m", Decimal("10"))
        confirmed = all(k in settings and settings[k].confirmed
                        for k in ("llm.price_input_per_1m", "llm.price_cached_per_1m", "llm.price_output_per_1m"))

        def usd(input_: int, cached: int, output: int) -> Decimal:
            return ((Decimal(input_) - Decimal(cached)) * p_in + Decimal(cached) * p_cached + Decimal(output) * p_out) / Decimal(1_000_000)

        usage = self._repo.get_usage_by_model()
        by_case: dict[str, list] = {}
        for u in self._metrics_repo.get_usage_by_case(None):
            by_case.setdefault(u.case_id, []).append(u)
        per_case = [{"caseId": cid, "calls": sum(x.calls for x in g), "tokens": sum(x.input_tokens + x.output_tokens for x in g),
                     "costUsd": usd(sum(x.input_tokens for x in g), sum(x.cached_tokens for x in g), sum(x.output_tokens for x in g))}
                    for cid, g in by_case.items()]
        per_case.sort(key=lambda x: x["caseId"], reverse=True)
        recent = self._repo.get_recent_calls(15)
        snap = self._metrics_report.build(None)

        calls = sum(u.calls for u in usage)
        input_ = sum(u.input_tokens for u in usage)
        cached = sum(u.cached_tokens for u in usage)
        output = sum(u.output_tokens for u in usage)
        cost = usd(input_, cached, output)
        avg_seconds = 0 if calls == 0 else sum(u.avg_ms * u.calls for u in usage) / calls / 1000.0

        groups: dict[str, list] = {}
        for u in usage:
            groups.setdefault(u.agent, []).append(u)
        agents = []
        for key, g in groups.items():
            label, what = AGENTS.get(key, (key, ""))
            n = sum(x.calls for x in g)
            agents.append({
                "key": key, "label": label, "what": what, "calls": n, "inputTokens": sum(x.input_tokens for x in g),
                "cachedTokens": sum(x.cached_tokens for x in g), "outputTokens": sum(x.output_tokens for x in g),
                "costUsd": usd(sum(x.input_tokens for x in g), sum(x.cached_tokens for x in g), sum(x.output_tokens for x in g)),
                "avgSeconds": 0 if n == 0 else sum(x.avg_ms * x.calls for x in g) / n / 1000.0,
                "slowestSeconds": max(x.max_ms for x in g) / 1000.0,
            })
        agents.sort(key=lambda a: a["costUsd"], reverse=True)

        lookups = snap.match_ai + snap.match_cache
        return {
            "generatedUtc": self._clock.now(),
            "totals": {
                "calls": calls, "inputTokens": input_, "cachedTokens": cached, "outputTokens": output, "totalTokens": input_ + output,
                "costUsd": cost, "costUsdWithoutCache": usd(input_, 0, output), "casesUsingAi": len(per_case),
                "costPerCaseUsd": 0 if not per_case else cost / len(per_case),
                "tokensPerCase": 0 if not per_case else (input_ + output) // len(per_case), "avgSeconds": avg_seconds,
            },
            "prices": {"model": next((u.model for u in usage if u.model is not None), ""), "inputPer1m": p_in, "cachedPer1m": p_cached,
                       "outputPer1m": p_out, "confirmed": confirmed},
            "agents": agents,
            "cases": per_case,
            "savings": {
                "courses": snap.courses, "byEarlierDecision": snap.reuse_exact, "matcherFromModel": snap.match_ai, "matcherFromCache": snap.match_cache,
                "matcherNoCall": snap.match_none, "cacheHitPercent": 0 if lookups == 0 else _round(100.0 * snap.match_cache / lookups),
                "callsAvoided": snap.reuse_saved_calls + snap.match_cache,
            },
            "speed": {
                "flaggedToTold": snap.total.text, "firstResponse": snap.receipt.text, "waitingOnStudent": snap.student_wait.text,
                "waitingOnEvaluator": snap.evaluator_wait.text, "systemToPacket": snap.system_to_packet.text, "systemToTell": snap.system_to_tell.text,
            },
            "recent": [{
                "atUtc": r.at, "caseId": r.case_id, "agent": AGENTS.get(r.agent, (r.agent, ""))[0], "model": r.model, "inputTokens": r.input_tokens,
                "cachedTokens": r.cached_tokens, "outputTokens": r.output_tokens, "seconds": (r.elapsed_ms or 0) / 1000.0,
                "costUsd": usd(r.input_tokens, r.cached_tokens, r.output_tokens),
            } for r in recent],
        }
