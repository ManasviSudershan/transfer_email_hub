"""Port of MetricsReport.cs.

Task 8.1: the supporting numbers for the Team Response. The one committed outcome is the median time from a course being flagged "maybe" to the student
being told the decision, split into who is waiting (student, evaluator) and what the system itself adds.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from transfer_agent.domain.rules.credit_conversion import try_parse_decimal
from transfer_agent.data.repositories.metrics_repository import MetricsRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository


def _round_half_up(value: float, places: int) -> Decimal:
    """.NET custom numeric formats round half away from zero (on the shortest round-trip decimal of the double)."""
    return Decimal(repr(float(value))).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _fmt0(value: float) -> str:
    return format(_round_half_up(value, 0), "f")


def _fmt_hash(value: float) -> str:
    """The .NET format "0.#"."""
    text = format(_round_half_up(value, 1), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _fmt4(value: Decimal) -> str:
    return format(Decimal(value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP), "f")


@dataclass(frozen=True, slots=True)
class Median:
    n: int
    minutes: float | None

    @property
    def text(self) -> str:
        m = self.minutes
        if m is None:
            return "n/a (no data)"
        if m < 1:
            return f"{_fmt0(m * 60)} seconds (n={self.n})"
        if m < 120:
            return f"{_fmt_hash(m)} minutes (n={self.n})"
        return f"{_fmt_hash(m / 60)} hours (n={self.n})"


@dataclass(frozen=True, slots=True)
class AgentCost:
    agent: str
    calls: int
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    usd: Decimal


@dataclass(frozen=True, slots=True)
class MetricsSnapshot:
    cases: int
    by_status: Sequence[tuple[str, int]]
    courses: int
    flagged: int
    reuse_exact: int
    reuse_saved_calls: int
    match_ai: int
    match_cache: int
    match_none: int
    match_unreadable: int
    agents: Sequence[AgentCost]
    total_usd: Decimal
    total_usd_uncached: Decimal
    usd_per_case: Decimal
    tokens_per_case: int
    usd_per_case_with_model: Decimal
    total: Median
    system_to_ask: Median
    student_wait: Median
    system_to_packet: Median
    evaluator_wait: Median
    system_to_tell: Median
    receipt: Median
    prices_confirmed: bool


def _median(minutes: Iterable[float]) -> Median:
    lst = sorted(minutes)
    n = len(lst)
    if n == 0:
        return Median(0, None)
    return Median(n, lst[n // 2] if n % 2 == 1 else (lst[n // 2 - 1] + lst[n // 2]) / 2)


def _minutes(frm: datetime, to: datetime) -> float:
    return (to - frm).total_seconds() / 60


class MetricsReport:
    def __init__(self, metrics: MetricsRepository, rules: RulesConfigRepository) -> None:
        self._metrics = metrics
        self._rules = rules

    def build(self, case_ids: Collection[str] | None = None) -> MetricsSnapshot:
        settings = {r.key: r for r in self._rules.get_all()}

        def price(key: str, default: Decimal) -> Decimal:
            r = settings.get(key)
            v = try_parse_decimal(r.value) if r is not None else None
            return v if v is not None else default

        p_in = price("llm.price_input_per_1m", Decimal("2.5"))
        p_cached = price("llm.price_cached_per_1m", Decimal("1.25"))
        p_out = price("llm.price_output_per_1m", Decimal(10))
        confirmed = all(k in settings and settings[k].confirmed
                        for k in ("llm.price_input_per_1m", "llm.price_cached_per_1m", "llm.price_output_per_1m"))

        by_case = self._metrics.get_usage_by_case(case_ids)

        def usd(inp: int, cached: int, out: int) -> Decimal:
            return (Decimal(inp - cached) * p_in + Decimal(cached) * p_cached + Decimal(out) * p_out) / Decimal(1_000_000)

        grouped: dict[str, list] = defaultdict(list)
        for u in by_case:
            grouped[u.agent].append(u)
        agents = [AgentCost(name, sum(x.calls for x in g), sum(x.input_tokens for x in g), sum(x.output_tokens for x in g), sum(x.cached_tokens for x in g),
                            usd(sum(x.input_tokens for x in g), sum(x.cached_tokens for x in g), sum(x.output_tokens for x in g)))
                  for name, g in sorted(grouped.items())]
        total = sum((a.usd for a in agents), Decimal(0))

        statuses = self._metrics.get_case_counts(case_ids)
        cases = sum(s[1] for s in statuses)
        cases_with_model = len({u.case_id for u in by_case})
        steps = {s.step: s for s in self._metrics.get_reuse_steps(case_ids)}
        sources = {s.source: s.count for s in self._metrics.get_match_sources(case_ids)}
        timelines = self._metrics.get_timelines(case_ids)
        told = [t for t in timelines if t.told_at is not None and t.decided_at is not None]
        receipts = self._metrics.get_receipt_latencies(case_ids)

        exact = steps.get("exact")
        return MetricsSnapshot(
            cases, statuses, self._metrics.count_courses(case_ids), len(timelines),
            exact.count if exact is not None else 0, exact.saved_llm_calls if exact is not None else 0,
            sources.get("ai", 0), sources.get("cache", 0), sources.get("none", 0), sources.get("unreadable", 0) + sources.get("link", 0),
            agents, total, sum((usd(a.input_tokens, 0, a.output_tokens) for a in agents), Decimal(0)),
            Decimal(0) if cases == 0 else total / Decimal(cases),
            0 if cases == 0 else int(sum(a.input_tokens + a.output_tokens for a in agents) / cases),
            Decimal(0) if cases_with_model == 0 else total / Decimal(cases_with_model),
            _median(_minutes(t.flagged_at, t.told_at) for t in told),
            _median(_minutes(t.flagged_at, t.requested_at) for t in told if t.requested_at is not None),
            _median(_minutes(t.requested_at, t.received_at) for t in told if t.requested_at is not None and t.received_at is not None),
            _median(_minutes(t.received_at, t.packet_sent_at) for t in told if t.received_at is not None and t.packet_sent_at is not None),
            _median(_minutes(t.packet_sent_at, t.decided_at) for t in told if t.packet_sent_at is not None),
            _median(_minutes(t.decided_at, t.told_at) for t in told),
            _median(_minutes(r.picked_up_at, r.receipt_sent_at) for r in receipts), confirmed)

    @staticmethod
    def render(m: MetricsSnapshot, title: str = "Measured metrics") -> str:
        out: list[str] = []

        def line(text: str = "") -> None:
            out.append(text + "\n")

        def pct(a: int, b: int) -> str:
            return "n/a" if b == 0 else f"{_fmt0(100.0 * a / b)}%"

        line(f"# {title}")
        line()
        line(f"Cases measured: {m.cases} ({', '.join(f'{count} {status}' for status, count in m.by_status)}); courses: {m.courses}; "
             f"courses that needed a syllabus (\"maybe\"): {m.flagged}.")
        line()

        line('## The one outcome: a course flagged "maybe" -> the student is told the decision')
        line()
        line(f"- Median, flagged -> student told: **{m.total.text}**")
        line("- Where the time goes (median per course):")
        line(f"  - system, flagged -> syllabus asked: {m.system_to_ask.text}")
        line(f"  - **waiting on the student** (asked -> syllabus received): {m.student_wait.text}")
        line(f"  - system, syllabus received -> packet at the evaluator (matching included): {m.system_to_packet.text}")
        line(f"  - **waiting on the evaluator** (packet sent -> decision confirmed): {m.evaluator_wait.text}")
        line(f"  - system, decision confirmed -> student told: {m.system_to_tell.text}")
        line(f"- Time to first response (message picked up -> receipt sent): {m.receipt.text}")
        line()

        line("## Reuse and cost")
        line()
        line(f"- Courses resolved by an earlier BU decision (no matcher call, no evaluator): {m.reuse_exact} of {m.courses} ({pct(m.reuse_exact, m.courses)}); "
             f"model calls saved: {m.reuse_saved_calls}")
        line(f"- Matcher answers: {m.match_ai} from the model, {m.match_cache} from the cache (cache-hit rate {pct(m.match_cache, m.match_ai + m.match_cache)}), "
             f"{m.match_none} without a call (nothing resembled the course), {m.match_unreadable} needing a person to read the syllabus")
        line("- Model usage and cost" + ("" if m.prices_confirmed else " (prices are UNVERIFIED third-party list prices in rule_settings; replace them with your Azure prices)") + ":")
        line("  | Agent | Calls | Input tokens | of which cached | Output tokens | Cost (USD) |")
        line("  |---|---|---|---|---|---|")
        for a in m.agents:
            line(f"  | {a.agent} | {a.calls} | {a.input_tokens} | {a.cached_tokens} | {a.output_tokens} | {_fmt4(a.usd)} |")
        line(f"  | **total** | {sum(a.calls for a in m.agents)} | {sum(a.input_tokens for a in m.agents)} | {sum(a.cached_tokens for a in m.agents)} | "
             f"{sum(a.output_tokens for a in m.agents)} | **{_fmt4(m.total_usd)}** |")
        line(f"- The same calls with NO prompt-cache discount (worst case, e.g. the first run of the day): {_fmt4(m.total_usd_uncached)} USD. "
             "Cached tokens are input the model service had already seen in a recent call; they are billed at the cached price.")
        line(f"- Per case: {_fmt4(m.usd_per_case)} USD and {m.tokens_per_case} tokens on average over all cases; "
             f"{_fmt4(m.usd_per_case_with_model)} USD over the cases that used the model at all.")
        return "".join(out)
