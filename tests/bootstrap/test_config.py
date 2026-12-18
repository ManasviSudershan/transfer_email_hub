import json
from pathlib import Path

from transfer_agent.agents.llm.claude_options import ClaudeOptions
from transfer_agent.data.connection import SqlOptions
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.bootstrap.config import APPSETTINGS, Config, options_from_section


def load(tmp_path, local=None, env=None, args=()):
    lp = tmp_path / "config.local.json"
    if local is not None:
        lp.write_text(json.dumps(local), encoding="utf-8")
    return Config.load(list(args), env=env or {}, local=lp)


def test_appsettings_defaults(tmp_path):
    c = load(tmp_path)
    assert c.get("Anthropic:Model") == "claude-haiku-5-5"
    assert c.get("Database:ConnectionString") == ""
    assert c.get("Storage:Root") == "./storage" and c.get("Workbook:Path") == "../data/BU_Transfer_Program_Course_Match.xlsx"
    assert c.get("KeyVault") is None and c.get("AzureOpenAI:Endpoint") is None
    assert c.get("Mail:ImapHost") == "imap.gmail.com" and c.get("missing", "dflt") == "dflt"


def test_layers_override_in_order(tmp_path):
    c = load(tmp_path, local={"mail": {"AppPassword": "local-pw", "User": "local@x"}, "Anthropic": {"ApiKey": "k1"}},
             env={"Mail__User": "env@x", "Anthropic__ApiKey": "k2", "PORT": "9000"},
             args=["--Mail:User=cli@x", "--demo", "--Web:Enabled=true"])
    assert c.get("Mail:AppPassword") == "local-pw"          # local only
    assert c.get("MAIL:USER") == "cli@x"                      # cli beats env beats local beats appsettings; keys are case-insensitive
    assert c.get("Anthropic:ApiKey") == "k2" and c.get("PORT") == "9000"
    assert c.get_bool("Web:Enabled") is True
    assert c.get("demo") is None                              # a bare flag is not configuration


def test_get_bool_variants(tmp_path):
    c = Config({"A": True, "B": "False", "C": "TRUE", "D": "junk", "E": 0})
    assert c.get_bool("A") and not c.get_bool("B") and c.get_bool("C") and c.get_bool("D", True) and not c.get_bool("E", True)
    assert c.get_bool("nope", True) is True and c.get_bool("nope") is False


def test_section_and_nesting():
    c = Config({"Mail": {"User": "u", "Deep": {"X": 1}}})
    s = c.section("mail")
    assert s == {"User": "u", "Deep": {"X": 1}}
    s["User"] = "changed"
    assert c.get("Mail:User") == "u" and c.section("none") == {}
    assert c.get("Mail") is None   # a section is not a value


def test_options_dataclasses(tmp_path):
    c = load(tmp_path, local={"Mail": {"AppPassword": "pw"}, "Database": {"ConnectionString": "postgresql://u:p@h:5432/postgres"}}, env={"Mail__SmtpPort": "587"})
    m = c.options(MailOptions, "Mail")
    assert m.app_password == "pw" and m.smtp_port == 587 and m.imap_port == 993 and m.user == "bu.transfer.intake@gmail.com"
    assert c.options(SqlOptions, "Database").connection_string == "postgresql://u:p@h:5432/postgres"
    o = ClaudeOptions.from_config(c.section("Anthropic"))
    assert o.model == "claude-haiku-5-5" and o.api_key == ""
    assert options_from_section(SqlOptions, {}).connection_string == ""


def test_connection_string_alias_and_precedence(tmp_path):
    from transfer_agent.bootstrap.container import build_container

    old = load(tmp_path, local={"Sql": {"ConnectionString": "postgresql://old"}})
    assert build_container(old, []).sql_options.connection_string == "postgresql://old"
    both = load(tmp_path, local={"Sql": {"ConnectionString": "postgresql://old"}, "Database": {"ConnectionString": "postgresql://new"}})
    assert build_container(both, []).sql_options.connection_string == "postgresql://new"
    env = Config.load([], env={"Database__ConnectionString": "postgresql://env"}, local=tmp_path / "none.json")
    assert build_container(env, []).sql_options.connection_string == "postgresql://env"


def test_path_resolution_workbook_and_storage():
    c = Config.load([], env={})
    wb = c.resolve_path(c.get("Workbook:Path"))
    assert wb.name == "BU_Transfer_Program_Course_Match.xlsx" and wb.is_file() and wb.parent == c.repo_root / "data"
    st = c.resolve_path(c.get("Storage:Root"))
    assert st == c.repo_root / "storage"
    assert c.resolve_path(str(wb)) == wb


def test_local_example_is_valid_json_and_ignored():
    root = APPSETTINGS.parents[2]
    ex = json.loads((root / "config.local.example.json").read_text(encoding="utf-8"))
    assert {"Mail", "Anthropic", "Decision"} <= set(ex) and "AppPassword" in ex["Mail"] and "ApiKey" in ex["Anthropic"] and "HmacKey" in ex["Decision"]
    assert "config.local.json" in (root / ".gitignore").read_text()
