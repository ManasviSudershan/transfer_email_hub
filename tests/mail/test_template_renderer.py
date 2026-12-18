"""TemplateRenderer / EmailLayout. The golden file holds what the C# renderer (Scriban 7.5.3) produced for every seeded template."""
import hashlib
import json
from pathlib import Path

import pytest

from transfer_agent.mail import email_layout
from transfer_agent.mail.template_renderer import EmailTemplateError, render

from .seed_templates import build_models, load_seed_templates

GOLDEN = json.loads((Path(__file__).parent / "golden_templates.json").read_text(encoding="utf-8"))


def r(text, model=None, subject="s"):
    return render(subject, text, None, model or {}).text


def test_plain_values_and_null():
    assert r("a {{ x }} b {{ n }}|", {"x": "q", "n": None}) == "a q b |"


def test_booleans_print_lowercase():
    assert r("{{ t }} {{ f }}", {"t": True, "f": False}) == "true false"


def test_numbers_keep_scale():
    from decimal import Decimal

    assert r("{{ d }} {{ f }} {{ g }}", {"d": Decimal("4.00"), "f": 4.0, "g": 2.5}) == "4.00 4 2.5"


def test_truthiness_only_null_and_false_are_false():
    t = "{{ if v }}T{{ else }}F{{ end }}"
    assert r(t, {"v": ""}) == "T"
    assert r(t, {"v": 0}) == "T"
    assert r(t, {"v": []}) == "T"
    assert r(t, {"v": None}) == "F"
    assert r(t, {"v": False}) == "F"


def test_empty_first_name_greeting_quirk():
    # "Hello{{ if first_name }} {{ first_name }}{{ end }}," with an empty name keeps the space, as in the C# worker
    assert r("Hello{{ if first_name }} {{ first_name }}{{ end }},", {"first_name": ""}) == "Hello ,"
    assert r("Hello{{ if first_name }} {{ first_name }}{{ end }},", {"first_name": None}) == "Hello,"


def test_else_if_chain():
    t = '{{ if x == "a" }}A{{ else if x == "b" }}B{{ else }}C{{ end }}'
    assert [r(t, {"x": v}) for v in "abc"] == ["A", "B", "C"]


def test_for_loop_and_loop_variables():
    t = "{{ for x in xs }}{{ if for.first }}[{{ end }}{{ x }}{{ if !for.last }},{{ end }}{{ end }}]"
    assert r(t, {"xs": ["a", "b", "c"]}) == "[a,b,c]"
    assert r("{{ for x in xs }}{{ for.index }}{{ for.length }}{{ end }}", {"xs": [1, 2]}) == "0212"


def test_for_else_runs_on_empty_list():
    assert r("{{ for x in xs }}x{{ else }}none{{ end }}", {"xs": []}) == "none"


def test_whitespace_control():
    t = "a\n  {{- for x in xs }}\n  {{ x }}\n  {{- end }}\nb"
    assert render("s", t, None, {"xs": ["1", "2"]}).text == "a\n  1\n  2\nb"
    assert r("a {{ if t -}}  \n  X  \n{{- end }} c", {"t": True}) == "a X c"


def test_standalone_tags_do_not_trim_lines():
    assert render("s", "l1\n{{ if t }}\nl2\n{{ end }}\nl3", None, {"t": True}).text == "l1\n\nl2\n\nl3"


def test_size_and_index_and_short_circuit():
    t = "{{ if g.size == 1 && g[0].c.size == 1 }}one{{ else }}many{{ end }}"
    assert r(t, {"g": []}) == "many"
    assert r(t, {"g": [{"c": [1]}]}) == "one"
    assert r("{{ g[5] }}|", {"g": [1]}) == "|"


def test_comparisons_and_arithmetic():
    assert r("{{ if n > 2 && n < 5 }}in{{ end }}", {"n": 3}) == "in"
    assert r("{{ n != 0 }}", {"n": 3}) == "true"
    assert r('{{ n == "3" }}', {"n": 3}) == "true"
    assert r("{{ 10 / 4 }} {{ 10 / 5 }} {{ 7 % 4 }} {{ -n }}", {"n": 3}) == "2.5 2 3 -3"
    assert r('{{ "a" + n }}', {"n": 3}) == "a3"


def test_assignment_is_global_and_prints_nothing():
    t = '{{ c = "red" }}{{ for x in xs }}{{ c }}{{ end }}'
    assert r(t, {"xs": [1, 2]}) == "redred"
    assert r("{{ a = 5 }}{{ a + 1 }}") == "6"


def test_assignment_persists_across_subject_text_html():
    out = render("{{ v = 'S' }}", "{{ v }}", "{{ v }}", {})
    assert out.text == "S" and "S" in out.html


def test_html_escape_matches_webutility():
    assert r("{{ s | html.escape }}", {"s": "a'b\"<&>é x \U0001F600"}) == "a&#39;b&quot;&lt;&amp;&gt;&#233;&#160;x &#128512;"
    assert r("{{ n | html.escape }}|", {"n": None}) == "|"
    assert r("{{ i | html.escape }}", {"i": 3}) == "3"


def test_values_are_never_parsed_as_template_code():
    assert r("{{ f }}", {"f": "{{ secret }}"}) == "{{ secret }}"


def test_strict_variables():
    with pytest.raises(EmailTemplateError):
        r("{{ missing }}")
    with pytest.raises(EmailTemplateError):
        r("{{ o.nope }}", {"o": {"a": 1}})
    with pytest.raises(EmailTemplateError):
        r("{{ n.x }}", {"n": None})


def test_parse_errors_are_reported():
    with pytest.raises(EmailTemplateError, match="Email template error"):
        r("{{ end }}")
    with pytest.raises(EmailTemplateError, match="Email template error"):
        r("{{ if x }}no end", {"x": 1})


def test_subject_is_one_line_and_trimmed():
    out = render("  [{{ a }}]\r\n second {{ b }}\n\n", "t", None, {"a": "A", "b": "x\ny"})
    assert out.subject == "[A]  second x y"  # parts are joined with one space, the second keeps its own leading space


def test_text_and_html_are_trimmed_and_html_is_wrapped():
    out = render("Subj <&>", "\n  body \n", "\n<p>hi</p>\n", {})
    assert out.text == "body"
    assert out.html.startswith("<!doctype html>")
    assert "<title>Subj &lt;&amp;&gt;</title>" in out.html
    assert "\n<p>hi</p>\n</td></tr>" in out.html
    assert out.html.endswith("</body></html>")


def test_no_html_template_gives_none():
    assert render("s", "t", None, {}).html is None


def test_email_layout_wrap_uses_font():
    html = email_layout.wrap("<b>x</b>", "T")
    assert email_layout.FONT in html and "BOSTON UNIVERSITY" in html and "<b>x</b>" in html


def test_seeded_templates_are_found():
    keys = {t.key for t in load_seed_templates()}
    assert {"receipt", "status_update", "evaluator_packet", "login_code"} <= keys
    assert len(keys) == 16


@pytest.mark.parametrize("variant", [0, 1, 2])
def test_every_seeded_template_matches_the_csharp_output(variant):
    """Rendered with generated models, the output equals the Scriban output recorded from the C# renderer (subject in full, text and html as sha256)."""
    checked = 0
    for t in load_seed_templates():
        model = build_models([t.subject, t.text, t.html])[variant]
        out = render(t.subject, t.text, t.html, model)
        g = GOLDEN[f"{t.key}#{variant}"]
        assert out.subject == g["subject"], t.key
        assert hashlib.sha256(out.text.encode("utf-8")).hexdigest() == g["text_sha256"], f"{t.key} text"
        if t.html is None:
            assert g["html_sha256"] is None
        else:
            assert hashlib.sha256(out.html.encode("utf-8")).hexdigest() == g["html_sha256"], f"{t.key} html"
        checked += 1
    assert checked == 16
