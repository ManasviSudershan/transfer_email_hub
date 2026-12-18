"""The hand-wired object graph (replaces the .NET DI container).

`build_container(config, args, overrides)` creates every service once, in the order and with the dependencies of the registrations in
Program.cs. Services are reachable as attributes named after the snake_case of the C# class name (`container.schema_migrator`,
`container.case_repository`, `container.message_processor` ...); interfaces are reachable under their own names too (`mail_gateway`,
`file_store`, `course_matcher`, `status_notifier` ...). `overrides` replaces a registration before anything depends on it (what the
C# test flags did with `builder.Services.AddSingleton<IMailGateway>(recording)`): a plain value is used as is, a plain function is
called with the container built so far and its result used.
"""
from __future__ import annotations

import dataclasses
import inspect
import re
import types
from pathlib import Path
from typing import Any, Mapping, Sequence

from transfer_agent.agents.llm.claude_client import create_client
from transfer_agent.agents.llm.claude_options import ClaudeOptions
from transfer_agent.agents.course_matcher import ClaudeCourseMatcher
from transfer_agent.agents.decision_interpreter import ClaudeDecisionInterpreter
from transfer_agent.agents.llm.model_ping import ModelPing
from transfer_agent.agents.outcome_deriver import OutcomeDeriver
from transfer_agent.agents.transcript_parser import TranscriptParser
from transfer_agent.domain.clock import Clock
from transfer_agent.data.repositories.alert_repositories import PacketReminderRepository, StaffAlertRepository
from transfer_agent.data.repositories.bu_syllabus_repository import BuSyllabusRepository
from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.connection import DbPing, SqlConnectionFactory, SqlOptions
from transfer_agent.data.repositories.course_repository import CourseRepository
from transfer_agent.data.repositories.dashboard_repository import DashboardRepository
from transfer_agent.data.repositories.decision_repository import DecisionRepository
from transfer_agent.data.repositories.document_repository import DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.format_repository import FormatRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository
from transfer_agent.data.repositories.info_answer_repository import InfoAnswerRepository
from transfer_agent.data.repositories.llm_usage_repository import LlmUsageRepository
from transfer_agent.data.repositories.login_repository import LoginRepository
from transfer_agent.data.repositories.match_repository import MatchRepository
from transfer_agent.data.repositories.metrics_repository import MetricsRepository
from transfer_agent.data.repositories.outbound_log_repository import OutboundLogRepository
from transfer_agent.data.repositories.packet_repository import PacketRepository
from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.schema.schema_migrator import SchemaMigrator
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.data.repositories.status_repository import StatusRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.data.loaders.workbook_loader import WorkbookLoader
from transfer_agent.mail.imap_mail_gateway import ImapMailGateway
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.bootstrap.config import Config, options_from_section
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
from transfer_agent.infrastructure.local_file_store import LocalFileStore, StorageOptions
from transfer_agent.infrastructure.mail_loop import MailLoop
from transfer_agent.infrastructure.mail_options_extra import DecisionOptions
from transfer_agent.infrastructure.mail_worker import MailWorker
from transfer_agent.infrastructure.status_board import StatusBoard
from transfer_agent.application.bu_syllabus_loader import BuSyllabusLoader
from transfer_agent.application.case_snapshot import CaseSnapshotLoader
from transfer_agent.application.decision_capture import DecisionCapture
from transfer_agent.application.decision_verifier import DecisionVerifier
from transfer_agent.application.document_reviewer import DocumentReviewer, LiveDocumentAnalyzer
from transfer_agent.application.equivalency_stage import EquivalencyStage
from transfer_agent.application.evaluator_reminders import EvaluatorReminders
from transfer_agent.application.facts_builder import DbCaseDirectory, FactsBuilder
from transfer_agent.application.format_memory import FormatMemory
from transfer_agent.application.info_answer_stage import InfoAnswerStage
from transfer_agent.application.matching_stage import MatchingStage
from transfer_agent.application.message_processor import MessageProcessor
from transfer_agent.application.metrics_report import MetricsReport
from transfer_agent.application.packet_stage import PacketStage
from transfer_agent.application.posting_stage import PostingStage, StaffDirectory
from transfer_agent.application.staff_alerts import StaffAlerts
from transfer_agent.application.status_stage import StatusStage
from transfer_agent.application.syllabus_intake import SyllabusIntake
from transfer_agent.application.syllabus_reminders import ReminderLoop, SyllabusReminders
from transfer_agent.application.syllabus_request_stage import SyllabusRequestStage
from transfer_agent.web.auth_service import AuthService
from transfer_agent.web.dashboard import DashboardService
from transfer_agent.web.status_web import LoopHealth, StatusWebHost
from transfer_agent.web.student_portal import StudentPortalService


def snake(name: str) -> str:
    """CaseSnapshotLoader -> case_snapshot_loader, IMailGateway -> imail_gateway."""
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
    return s.lower()


# interface / alias names -> the registered name they resolve to
ALIASES: dict[str, str] = {
    "mail_gateway": "imap_mail_gateway", "imail_gateway": "imap_mail_gateway",
    "isql_connection_factory": "sql_connection_factory", "connection_factory": "sql_connection_factory",
    "factory": "sql_connection_factory", "sql": "sql_connection_factory",
    "file_store": "local_file_store", "ifile_store": "local_file_store",
    "document_analyzer": "live_document_analyzer", "idocument_analyzer": "live_document_analyzer",
    "course_matcher": "claude_course_matcher", "icourse_matcher": "claude_course_matcher",
    "decision_interpreter": "claude_decision_interpreter", "idecision_interpreter": "claude_decision_interpreter",
    "status_notifier": "status_stage", "istatus_notifier": "status_stage",
    "packet_dispatcher": "packet_stage", "ipacket_dispatcher": "packet_stage",
    "idecision_verifier": "decision_verifier", "staff_directory_service": "staff_directory",
    "istaff_directory": "staff_directory", "case_directory": "db_case_directory", "icase_directory": "db_case_directory",
    "time_provider": "clock", "client": "claude_client", "model_client": "claude_client",
    "anthropic_client": "claude_client", "anthropic_options": "claude_options",
}


class Container:
    def __init__(self, config: Config, args: Sequence[str]) -> None:
        self._items: dict[str, Any] = {}
        self.config = config
        self.args = list(args)
        self.repo_root: Path = config.repo_root

    def register(self, name: str, value: Any) -> Any:
        self._items[name] = value
        return value

    def has(self, name: str) -> bool:
        return name in self._items or ALIASES.get(name) in self._items

    def get(self, name: str, default: Any = None) -> Any:
        if name in self._items:
            return self._items[name]
        target = ALIASES.get(name)
        return self._items.get(target, default) if target else default

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        items = self.__dict__.get("_items", {})
        if name in items:
            return items[name]
        target = ALIASES.get(name)
        if target and target in items:
            return items[target]
        raise AttributeError(f"the container has no service '{name}'")

    def names(self) -> list[str]:
        return sorted(self._items)


def _construct(cls: type, **candidates: Any) -> Any:
    """Calls cls(...) with the candidates the constructor accepts (used for classes ported by other agents, whose exact
    parameter list is not fixed by the contract)."""
    params = inspect.signature(cls).parameters
    kwargs = {k: v for k, v in candidates.items() if k in params}
    missing = [n for n, p in params.items() if p.default is inspect.Parameter.empty and n not in kwargs
               and p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)]
    if missing:
        raise TypeError(f"{cls.__name__}: no value for required parameter(s) {', '.join(missing)}")
    return cls(**kwargs)


def build_container(config: Config, args: Sequence[str] | None = None, overrides: Mapping[str, Any] | None = None) -> Container:
    c = Container(config, args or [])
    ov = dict(overrides or {})

    def reg(name: str, make) -> Any:
        """Registers name: an override wins over the default factory `make` (a zero-argument function)."""
        if name in ov:
            v = ov[name]
            value = v(c) if isinstance(v, types.FunctionType) else v
        else:
            value = make()
        return c.register(name, value)

    # ---- options (the IOptions<X> sections)
    mail_options = reg("mail_options", lambda: config.options(MailOptions, "Mail"))
    claude_options = reg("claude_options", lambda: ClaudeOptions.from_config(config.section("Anthropic")))
    decision_options = reg("decision_options", lambda: DecisionOptions.from_config(config.section("Decision")))

    def sql_opts() -> SqlOptions:
        # Database:ConnectionString (Supabase / PostgreSQL); Sql:ConnectionString is still read as an alias of the old name
        o = options_from_section(SqlOptions, config.section("Database"))
        if (o.connection_string or "").strip():
            return o
        return options_from_section(SqlOptions, config.section("Sql"))

    sql_options = reg("sql_options", sql_opts)

    def storage_opts() -> StorageOptions:
        o = options_from_section(StorageOptions, config.section("Storage"))
        return dataclasses.replace(o, root=str(config.resolve_path(o.root)))

    storage_options = reg("storage_options", storage_opts)
    clock = reg("clock", Clock)

    # ---- model client and agents
    claude_client = reg("claude_client", lambda: create_client(claude_options))
    reg("model_ping", lambda: ModelPing(claude_client))
    reg("outcome_deriver", lambda: OutcomeDeriver(claude_client))
    transcript_parser = reg("transcript_parser", lambda: TranscriptParser(claude_client))

    # ---- data
    sql = reg("sql_connection_factory", lambda: SqlConnectionFactory(sql_options))
    reg("db_ping", lambda: DbPing(sql))
    format_repository = reg("format_repository", lambda: FormatRepository(sql))
    format_memory = reg("format_memory", lambda: FormatMemory(format_repository, transcript_parser))
    rules_config_repository = reg("rules_config_repository", lambda: RulesConfigRepository(sql))
    course_repository = reg("course_repository", lambda: CourseRepository(sql))
    equivalency_repository = reg("equivalency_repository", lambda: EquivalencyRepository(sql, format_repository))
    catalog_repository = reg("catalog_repository", lambda: CatalogRepository(sql))
    case_repository = reg("case_repository", lambda: CaseRepository(sql))
    email_template_repository = reg("email_template_repository", lambda: EmailTemplateRepository(sql))
    identity_repository = reg("identity_repository", lambda: IdentityRepository(sql))
    document_repository = reg("document_repository", lambda: DocumentRepository(sql))
    syllabus_request_repository = reg("syllabus_request_repository", lambda: SyllabusRequestRepository(sql))
    bu_syllabus_repository = reg("bu_syllabus_repository", lambda: BuSyllabusRepository(sql))
    match_repository = reg("match_repository", lambda: MatchRepository(sql))
    packet_repository = reg("packet_repository", lambda: PacketRepository(sql))
    decision_repository = reg("decision_repository", lambda: DecisionRepository(sql))
    info_answer_repository = reg("info_answer_repository", lambda: InfoAnswerRepository(sql))
    status_repository = reg("status_repository", lambda: StatusRepository(sql))
    llm_usage_repository = reg("llm_usage_repository", lambda: LlmUsageRepository(sql))
    metrics_repository = reg("metrics_repository", lambda: MetricsRepository(sql))
    schema_migrator = reg("schema_migrator", lambda: SchemaMigrator(sql))
    reg("workbook_loader", lambda: WorkbookLoader(sql, schema_migrator))
    status_folder_repository = reg("status_folder_repository", lambda: StatusFolderRepository(sql))
    processed_message_repository = reg("processed_message_repository", lambda: ProcessedMessageRepository(sql))
    outbound_log_repository = reg("outbound_log_repository", lambda: OutboundLogRepository(sql))
    dashboard_repository = reg("dashboard_repository", lambda: DashboardRepository(sql))
    login_repository = reg("login_repository", lambda: LoginRepository(sql))
    staff_alert_repository = reg("staff_alert_repository", lambda: StaffAlertRepository(sql))
    packet_reminder_repository = reg("packet_reminder_repository", lambda: PacketReminderRepository(sql))

    # ---- mail and files
    imap_mail_gateway = reg("imap_mail_gateway", lambda: ImapMailGateway(mail_options))
    guarded_mail_sender = reg("guarded_mail_sender", lambda: GuardedMailSender(imap_mail_gateway, outbound_log_repository, mail_options))
    local_file_store = reg("local_file_store", lambda: LocalFileStore(storage_options, str(config.repo_root)))
    db_case_directory = reg("db_case_directory", lambda: DbCaseDirectory(case_repository))

    # ---- stages, in the dependency order of the registrations
    loop_health = reg("loop_health", LoopHealth)
    metrics_report = reg("metrics_report", lambda: MetricsReport(metrics_repository, rules_config_repository))
    case_snapshot_loader = reg("case_snapshot_loader", lambda: CaseSnapshotLoader(
        case_repository, identity_repository, course_repository, decision_repository, syllabus_request_repository,
        packet_repository, match_repository, equivalency_repository))
    status_stage = reg("status_stage", lambda: StatusStage(
        case_snapshot_loader, status_repository, catalog_repository, rules_config_repository, email_template_repository,
        guarded_mail_sender, clock))
    staff_directory = reg("staff_directory", lambda: StaffDirectory(rules_config_repository))
    posting_stage = reg("posting_stage", lambda: PostingStage(
        case_snapshot_loader, status_repository, case_repository, catalog_repository, equivalency_repository,
        rules_config_repository, staff_directory, email_template_repository, guarded_mail_sender, clock))
    reg("bu_syllabus_loader", lambda: BuSyllabusLoader(bu_syllabus_repository, catalog_repository))

    equivalency_stage = reg("equivalency_stage", lambda: EquivalencyStage(
        course_repository, equivalency_repository, catalog_repository, case_repository, rules_config_repository, clock))
    syllabus_request_stage = reg("syllabus_request_stage", lambda: SyllabusRequestStage(
        course_repository, syllabus_request_repository, equivalency_repository, catalog_repository, case_repository,
        email_template_repository, guarded_mail_sender))
    syllabus_intake = reg("syllabus_intake", lambda: SyllabusIntake(
        syllabus_request_repository, course_repository, document_repository, case_repository, email_template_repository, guarded_mail_sender))
    syllabus_reminders = reg("syllabus_reminders", lambda: SyllabusReminders(
        syllabus_request_repository, case_repository, identity_repository, rules_config_repository, email_template_repository,
        guarded_mail_sender, clock))
    claude_course_matcher = reg("claude_course_matcher", lambda: ClaudeCourseMatcher(claude_client))
    matching_stage = reg("matching_stage", lambda: MatchingStage(
        course_repository, syllabus_request_repository, document_repository, local_file_store, bu_syllabus_repository,
        equivalency_repository, rules_config_repository, match_repository, case_repository, claude_course_matcher, llm_usage_repository))
    packet_stage = reg("packet_stage", lambda: PacketStage(
        course_repository, match_repository, syllabus_request_repository, document_repository, local_file_store,
        bu_syllabus_repository, catalog_repository, info_answer_repository, packet_repository, identity_repository, case_repository,
        equivalency_repository, email_template_repository, guarded_mail_sender, mail_options, decision_options))
    decision_verifier = reg("decision_verifier", lambda: DecisionVerifier(packet_repository, decision_options))
    claude_decision_interpreter = reg("claude_decision_interpreter", lambda: ClaudeDecisionInterpreter(claude_client))
    decision_capture = reg("decision_capture", lambda: DecisionCapture(
        packet_repository, decision_repository, course_repository, case_repository, identity_repository, catalog_repository,
        rules_config_repository, equivalency_repository, document_repository, syllabus_request_repository, email_template_repository,
        guarded_mail_sender, claude_decision_interpreter, status_stage, llm_usage_repository, mail_options))
    info_answer_stage = reg("info_answer_stage", lambda: InfoAnswerStage(
        course_repository, case_repository, info_answer_repository, document_repository, email_template_repository,
        guarded_mail_sender, packet_stage))

    live_document_analyzer = reg("live_document_analyzer", lambda: LiveDocumentAnalyzer(format_memory))
    document_reviewer = reg("document_reviewer", lambda: DocumentReviewer(
        live_document_analyzer, document_repository, case_repository, course_repository, rules_config_repository, equivalency_stage,
        syllabus_request_stage, email_template_repository, guarded_mail_sender, clock, status_stage, llm_usage_repository))
    facts_builder = reg("facts_builder", lambda: FactsBuilder(identity_repository, db_case_directory, mail_options, decision_verifier, staff_directory))
    reg("message_processor", lambda: MessageProcessor(
        imap_mail_gateway, facts_builder, processed_message_repository, status_folder_repository, case_repository, identity_repository,
        email_template_repository, document_repository, local_file_store, guarded_mail_sender, document_reviewer, syllabus_intake,
        matching_stage, packet_stage, decision_capture, info_answer_stage, status_stage, posting_stage, clock))
    reg("status_board", lambda: StatusBoard(imap_mail_gateway, status_folder_repository, processed_message_repository, case_repository))

    staff_alerts = reg("staff_alerts", lambda: StaffAlerts(
        staff_alert_repository, rules_config_repository, status_folder_repository, email_template_repository, guarded_mail_sender,
        imap_mail_gateway))
    reg("evaluator_reminders", lambda: EvaluatorReminders(
        packet_reminder_repository, rules_config_repository, email_template_repository, guarded_mail_sender, staff_alerts,
        decision_options, clock))

    # ---- web
    dashboard_service = reg("dashboard_service", lambda: DashboardService(
        dashboard_repository, rules_config_repository, metrics_report, metrics_repository, clock))
    auth_service = reg("auth_service", lambda: AuthService(
        login_repository, identity_repository, rules_config_repository, email_template_repository, guarded_mail_sender,
        decision_options, clock))
    student_portal_service = reg("student_portal_service", lambda: StudentPortalService(
        login_repository, case_snapshot_loader, catalog_repository, identity_repository, mail_options, clock))
    reg("status_web_host", lambda: StatusWebHost(config, sql, loop_health, dashboard_service, auth_service, student_portal_service))

    # ---- hosted services (threads; started by main.run_live, not here)
    reg("mail_loop", lambda: MailLoop(
        imap_mail_gateway, c.message_processor, processed_message_repository, status_folder_repository, c.status_board,
        schema_migrator, loop_health))
    reg("reminder_loop", lambda: ReminderLoop(
        syllabus_reminders, matching_stage, packet_stage, posting_stage, c.evaluator_reminders, staff_alerts))
    reg("mail_worker", lambda: MailWorker(imap_mail_gateway, c.model_ping, c.db_ping, sql_options, claude_options))

    # CaseTools lives with the CLI tools (Tools/CaseTools.cs); it is a service too, so it is registered when that module exists
    try:
        from transfer_agent.cli.diagnostics.case_tools import CaseTools
    except ImportError:
        CaseTools = None
    if CaseTools is not None or "case_tools" in ov:
        reg("case_tools", lambda: _construct(
            CaseTools, cases=case_repository, identities=identity_repository, documents=document_repository, courses=course_repository,
            files=local_file_store, reviewer=document_reviewer, match_repository=match_repository, matches=match_repository))
    return c
