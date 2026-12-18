# Python port: contract for all layers

Source of truth for behaviour: the C# code under `src/`, `tests/`, `tools/`. The port must preserve every rule, regex, threshold, prompt, template key, table/column name, folder key, status string and log/outcome wording. Do not "improve" behaviour.

## Stack
Python >= 3.11 (3.14 installed). Synchronous code (no asyncio): the mail loop and reminder loop run in threads, the web host is FastAPI + uvicorn in a thread.
DB: Supabase (PostgreSQL 15) over a direct connection with `psycopg` 3. `schema.sql` is the PostgreSQL translation of the T-SQL `Schema.sql` (citext for case-insensitive columns, RLS on every table) and runs as one multi-statement script; `supabase/schema.sql` is an identical copy for the SQL Editor.
LLM: Anthropic SDK, model from config (`claude-haiku-5-5`). No embeddings (BM25 only).
Mail: `imaplib` / `smtplib` (Gmail), same folders.
PDF: `pypdf` / `pdfplumber`. Excel: `openpyxl`. Tests: `pytest`.

## Layout (final, after the post-port restructure; the C# names are the origin of each part)
```
transfer_agent/
  domain/          <- src/TransferAgent.Core      (pure: no I/O, no DB, no mail, no AI)
    routing/ rules/ matching/ parsing/ decisions/ equivalency/ formats/ files/ status/
  data/            <- src/TransferAgent.Data      (connection.py, repositories/, schema/, loaders/)
  mail/            <- src/TransferAgent.Mail
  agents/          <- src/TransferAgent.Agents    (llm/ Claude clients, documents/, the agents)
  application/     <- Worker/Services             (workflow stages and services)
  infrastructure/  <- Worker/Infrastructure       (loops, status board, sender, file store)
  web/             <- Worker/Web
  bootstrap/       <- Worker config + container   (config.py, container.py, appsettings.json)
  cli/             <- Worker Program + Tools      (main.py, commands.py, diagnostics/)
tests/             mirrors the package (domain/, data/, mail/, agents/, application/, ...)
```
Rule: domain imports nothing from data/mail/agents/application. data/mail/agents import domain only. application imports those. bootstrap imports all; cli imports bootstrap.

## Naming
- C# `Namespace.ClassName.MethodAsync(args, ct)` -> `snake_case` module `class_name.py`, class `ClassName`, method `method(args)` (drop `Async`, drop `CancellationToken`).
- Static classes -> module-level functions in the module (`router.route_inbound(facts)`), or a class with @staticmethod where the C# name is used widely.
- C# `record` -> `@dataclass(frozen=True, slots=True)`; fields snake_case; keep field order and defaults.
- C# `enum` -> `enum.Enum` (use `str` mixin only if the string value is persisted). Persisted/compared strings (status, kinds) stay EXACTLY as in C#.
- `decimal` -> `decimal.Decimal` (credits, coverage). Never float for credits. Rounding mode must match C# (`truncate` etc.).
- `DateOnly` -> `datetime.date`; `DateTimeOffset`/`TimeProvider` -> `datetime` UTC aware plus an injectable `Clock` (`transfer_agent/domain/clock.py`: `Clock.now()` / `Clock.today()`).
- Regex: C# `Regex` options map to `re.IGNORECASE`; check `\p{L}` (use the `regex` module is NOT allowed; use `[^\W_]`-style or `str.isalpha()` logic to keep identical results) and `\b`, `$` semantics (`\Z` for end).
- Interfaces (`IMailGateway`, `ICourseMatcher`, ...) -> `typing.Protocol` or ABC in the same module as the implementation's base.
- Dependency injection: constructor arguments, wired by hand in `worker/main.py` (`build_container()`); no DI framework.
- Logging: stdlib `logging`, logger name = module `__name__`; keep message wording.
- Config: `transfer_agent/bootstrap/config.py` loads `appsettings.json` (JSON, same keys), overlaid by environment variables with `__` separators (`Database__ConnectionString`) and `config.local.json` (git-ignored, replaces user-secrets). `--Key=Value` CLI overrides like `--Web:Enabled=true`.

## DB conventions
- `transfer_agent/data/connection.py`: `SqlConnectionFactory.open()` returns a psycopg connection (autocommit off, session time zone UTC; repositories commit). Row helper `rows_as_dicts(cursor)`.
- Repositories take `SqlConnectionFactory`, write parameters as `@name` (as in the Dapper queries); `convert_named_params` turns them into psycopg `%s` markers (list values become `IN (%s, ...)`, never `= ANY(array)`, so `citext` columns stay case-insensitive). The SQL itself is PostgreSQL.
- Connection string: `Database:ConnectionString` (no default; `Sql:ConnectionString` is read as an alias), e.g. `postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require` (Supabase: Project Settings > Database > Connection string > Session pooler). Opening a connection with an empty string raises `InvalidOperationError`. Duplicate keys are SQLSTATE 23505 (`is_duplicate_key`).
- Live-database tests: set `TRANSFER_TEST_PG` to a scratch database URI (`tests/data/test_live_sql.py`); without it they are skipped. `tests/data/test_postgres_schema.py` validates `schema.sql` offline with `pglast`.

## LLM conventions (agents/)
- One module `agents/claude_client.py` creating `anthropic.Anthropic(api_key=...)` from config `Anthropic:ApiKey`, model `Anthropic:Model` (default `claude-haiku-5-5`).
- Keep the C# system prompts verbatim. Structured output: tool use with `input_schema` = the C# JSON schema and `tool_choice` forced; read the `tool_use` block input. Static prompt first, untrusted text last, mark the static part with `cache_control` {"type":"ephemeral"}.
- Return usage (input/output/cache-read tokens, elapsed) in the same shapes as `MatchModelUsage` / `ParseUsage` so `llm_usage` logging keeps working.
- Every agent sits behind a Protocol so stages are testable with fakes.

## Done criteria per layer
- Imports cleanly; `python -m pytest` passes for that layer; ported tests assert the same cases and expected values as the C# tests.
