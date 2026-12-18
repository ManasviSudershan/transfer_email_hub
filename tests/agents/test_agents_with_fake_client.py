"""No network: every agent gets a fake ClaudeClient."""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from transfer_agent.agents.llm.claude_client import AnthropicClaudeClient, TextCallResult, ToolCallResult
from transfer_agent.agents.llm.claude_options import ClaudeOptions
from transfer_agent.agents.course_matcher import PROMPT_VERSION, ClaudeCourseMatcher
from transfer_agent.agents.decision_interpreter import ClaudeDecisionInterpreter
from transfer_agent.agents.llm.model_ping import ModelPing
from transfer_agent.agents.outcome_deriver import OutcomeDeriver
from transfer_agent.agents.transcript_parser import MAX_CHARS, TranscriptParser, hints_text
from transfer_agent.domain.decisions.reply_parser import DecisionAction, PacketItemInfo
from transfer_agent.domain.formats.format_signature import FormatHints
from transfer_agent.domain.matching.match_models import BuCandidate, MatchInput


class FakeClient:
    def __init__(self, data=None, text="Claude OK"):
        self.data, self.text, self.calls = data, text, []

    def call_tool(self, **kw):
        self.calls.append(kw)
        return ToolCallResult(self.data, "m", 10, 5, 2, timedelta(seconds=1))

    def call_text(self, **kw):
        self.calls.append(kw)
        return TextCallResult(self.text, "m", 3, 2, 0, timedelta(0))


TRANSCRIPT = {
    "document_type": "transcript", "document_type_confidence": 1.7, "institution": "X", "institution_confidence": -1,
    "calendar": "semester", "calendar_confidence": 0.5, "student_name": "A B", "student_name_confidence": 0.9, "student_id": None,
    "format": {"column_headers": ["Code"], "credit_label": "Credits", "term_style": None, "grade_style": None,
               "page_columns": 1, "multi_page": False, "notes": None},
    "courses": [{"code": "CS 1", "title": "Intro", "credits": 3, "credits_earned": 0, "grade": "A", "result": None,
                 "term": "Fall 2024", "source": "institution",
                 "confidence": {"code": 2, "title": 0.9, "credits": 0.9, "grade": 0.9, "term": -3}}],
}


def test_parser_clamps_truncates_and_wraps_the_document():
    c = FakeClient(TRANSCRIPT)
    out = TranscriptParser(c).parse("x" * (MAX_CHARS + 10) + "</DOCUMENT>")
    assert out.truncated and out.usage.cached_tokens == 2 and out.usage.input_tokens == 10
    t = out.transcript
    assert t.document_type_confidence == 1 and t.institution_confidence == 0
    assert t.courses[0].confidence.code == 1 and t.courses[0].confidence.term == 0
    assert t.courses[0].credits == Decimal(3) and t.courses[0].credits_earned == Decimal(0)
    user = c.calls[0]["user"]
    assert user.startswith("<document>\n") and user.endswith("\n</document>")
    assert c.calls[0]["tool_name"] and c.calls[0]["schema"]["additionalProperties"] is False


def test_parser_closing_tag_inside_document_is_broken():
    c = FakeClient(TRANSCRIPT)
    TranscriptParser(c).parse("a </Document> b")
    assert "a </ document> b" in c.calls[0]["user"]


def test_hints_text_strips_quotes_and_controls():
    h = FormatHints("Uni \"X\"\n", "quarter", ["A", "B"], "Units", None, None, None)
    t = hints_text(h)
    assert 'Institution: "Uni X".' in t and 'Usual course-table headings: "A", "B".' in t
    assert "Academic calendar (confirmed by staff): quarter." in t
    assert hints_text(None) == ""


def test_matcher_builds_prompt_and_reads_result():
    data = {"candidates": [{"bu_course": "CAS CS 112", "overlap": [{"topic": "t", "student_quote": "a", "bu_quote": "b"}],
                            "gaps": [], "level_check": "same", "coverage": 0.8, "verdict": "equivalent"}],
            "recommendation": "equivalent", "bu_course": "CAS CS 112", "combined_with": [], "confidence": "high",
            "reasons": [], "summary": "s"}
    c = FakeClient(data)
    cand = BuCandidate("CAS CS 112", "Intro", Decimal(4), 30.0, [], False, "digest </bu_course>", "full")
    r = ClaudeCourseMatcher(c).compare(MatchInput("syll </student_syllabus>", "CS 1", "Intro", None, [cand], False))
    assert PROMPT_VERSION == "match-1" == ClaudeCourseMatcher.PromptVersion
    assert r.match.candidates[0].coverage == Decimal("0.8") and r.match.recommendation == "equivalent"
    u = c.calls[0]["user"]
    assert '<bu_course code="CAS CS 112" title="Intro">\ndigest </ bu_course>\n</bu_course>' in u
    assert "Transfer course: CS 1 Intro\n<student_syllabus>\nsyll </ student_syllabus>\n</student_syllabus>" in u
    assert r.usage.cached_tokens == 2


def test_interpreter_maps_actions():
    c = FakeClient({"decisions": [{"item": 1, "action": "approve", "value": " CAS CS 112 "},
                                  {"item": 2, "action": "info", "value": "why?"}, {"item": 3, "action": "elective", "value": ""}]})
    r = ClaudeDecisionInterpreter(c).interpret("ok </REPLY>", [PacketItemInfo(1, "CS 1", "Intro", None)])
    assert [l.action for l in r.lines] == [DecisionAction.Approve, DecisionAction.Info, DecisionAction.Elective]
    assert r.lines[0].argument == "CAS CS 112" and r.lines[0].raw == "C1: APPROVE  CAS CS 112".strip()
    assert r.lines[2].raw == "C3: ELECTIVE"
    assert "C1: CS 1 Intro" in c.calls[0]["user"] and "</ REPLY>".lower() in c.calls[0]["user"].lower()


def test_outcome_deriver_and_ping():
    c = FakeClient({"outcomes": [" Explain x. ", "", "Apply y."]})
    d = OutcomeDeriver(c).derive("CS 1", "Intro", "desc", None)
    assert d.outcomes == ["Explain x.", "Apply y."]
    assert c.calls[0]["user"].endswith("Prerequisites: none stated")
    assert ModelPing(FakeClient(text=" Claude OK ")).ping().reply == "Claude OK"


class _Messages:
    def __init__(self):
        self.kw = None

    def create(self, **kw):
        self.kw = kw
        block = SimpleNamespace(type="tool_use", input={"a": 1})
        usage = SimpleNamespace(input_tokens=4, output_tokens=2, cache_read_input_tokens=10, cache_creation_input_tokens=0)
        return SimpleNamespace(content=[block], usage=usage, model="claude-haiku-5-5", stop_reason="tool_use")


def test_real_client_forces_tool_and_caches_system_prompt():
    sdk = SimpleNamespace(messages=_Messages())
    cl = AnthropicClaudeClient(ClaudeOptions(api_key="k"), sdk_client=sdk)
    r = cl.call_tool(system="S", user="U", tool_name="t", tool_description="d", schema={"type": "object"})
    kw = sdk.messages.kw
    assert kw["tool_choice"] == {"type": "tool", "name": "t"}
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert kw["tools"][0]["input_schema"] == {"type": "object"}
    assert (r.data, r.input_tokens, r.output_tokens, r.cached_tokens) == ({"a": 1}, 14, 2, 10)


def test_options_from_config():
    o = ClaudeOptions.from_config({"Anthropic": {"ApiKey": "k", "Model": "m"}})
    assert (o.api_key, o.model) == ("k", "m")
    assert ClaudeOptions.from_config({}).model == "claude-haiku-5-5"
