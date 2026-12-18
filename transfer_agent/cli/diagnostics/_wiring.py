"""The object graph the integration tools (intake, pipeline) build around a stand-in mailbox, analyzer, matcher and interpreter. It mirrors
bootstrap/container.py (same constructors, same order) so the tools exercise the real stages; only the four edges are replaced."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from transfer_agent.domain.clock import Clock
from transfer_agent.data.repositories.bu_syllabus_repository import BuSyllabusRepository
from transfer_agent.data.repositories.case_repository import CaseRepository
from transfer_agent.data.repositories.catalog_repository import CatalogRepository
from transfer_agent.data.repositories.course_repository import CourseRepository
from transfer_agent.data.repositories.decision_repository import DecisionRepository
from transfer_agent.data.repositories.document_repository import DocumentRepository
from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository
from transfer_agent.data.repositories.equivalency_repository import EquivalencyRepository
from transfer_agent.data.repositories.format_repository import FormatRepository
from transfer_agent.data.repositories.identity_repository import IdentityRepository
from transfer_agent.data.repositories.info_answer_repository import InfoAnswerRepository
from transfer_agent.data.repositories.llm_usage_repository import LlmUsageRepository
from transfer_agent.data.repositories.match_repository import MatchRepository
from transfer_agent.data.repositories.outbound_log_repository import OutboundLogRepository
from transfer_agent.data.repositories.packet_repository import PacketRepository
from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository
from transfer_agent.data.repositories.rules_config_repository import RulesConfigRepository
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.data.repositories.status_repository import StatusRepository
from transfer_agent.data.repositories.syllabus_request_repository import SyllabusRequestRepository
from transfer_agent.mail.mail_options import MailOptions
from transfer_agent.infrastructure.guarded_mail_sender import GuardedMailSender
from transfer_agent.infrastructure.local_file_store import LocalFileStore
from transfer_agent.application.case_snapshot import CaseSnapshotLoader
from transfer_agent.application.decision_capture import DecisionCapture
from transfer_agent.application.decision_verifier import DecisionVerifier
from transfer_agent.application.document_reviewer import DocumentReviewer
from transfer_agent.application.equivalency_stage import EquivalencyStage
from transfer_agent.application.facts_builder import DbCaseDirectory, FactsBuilder
from transfer_agent.application.info_answer_stage import InfoAnswerStage
from transfer_agent.application.matching_stage import MatchingStage
from transfer_agent.application.message_processor import MessageProcessor
from transfer_agent.application.packet_stage import NoPackets, PacketStage
from transfer_agent.application.posting_stage import PostingStage, StaffDirectory
from transfer_agent.application.status_stage import StatusStage
from transfer_agent.application.syllabus_intake import SyllabusIntake
from transfer_agent.application.syllabus_reminders import SyllabusReminders
from transfer_agent.application.syllabus_request_stage import SyllabusRequestStage
from transfer_agent.cli.diagnostics._common import decision_options


def build(factory: Any, gateway: Any, *, analyzer: Any, matcher: Any, interpreter: Any = None, packets: Any = None, info_dispatcher: Any = None,
          storage_root: str, decision_key: str, mail_user: str, clock: Clock | None = None) -> SimpleNamespace:
    """packets is what the message processor calls when recommendations are ready (default: nothing); info_dispatcher is what the info-answer stage
    calls to send a new packet (default: the same). matcher / interpreter may be None where the tool never reaches them."""
    clock = clock or Clock()
    mail_opts = MailOptions(user=mail_user)
    dec_opts = decision_options(decision_key)
    w = SimpleNamespace(factory=factory, gateway=gateway, mail_options=mail_opts, decision_options=dec_opts, clock=clock, storage_root=storage_root)
    w.format_repository = FormatRepository(factory)
    w.identities = IdentityRepository(factory)
    w.cases = CaseRepository(factory)
    w.processed = ProcessedMessageRepository(factory)
    w.documents = DocumentRepository(factory)
    w.courses = CourseRepository(factory)
    w.templates = EmailTemplateRepository(factory)
    w.rules = RulesConfigRepository(factory)
    w.catalog = CatalogRepository(factory)
    w.equivalencies = EquivalencyRepository(factory, w.format_repository)
    w.syllabus_repo = SyllabusRequestRepository(factory)
    w.status_repo = StatusRepository(factory)
    w.match_repo = MatchRepository(factory)
    w.packet_repo = PacketRepository(factory)
    w.decision_repo = DecisionRepository(factory)
    w.info_repo = InfoAnswerRepository(factory)
    w.bu_syllabi = BuSyllabusRepository(factory)
    w.llm_usage = LlmUsageRepository(factory)
    w.folders = StatusFolderRepository(factory)
    w.guarded = GuardedMailSender(gateway, OutboundLogRepository(factory), mail_opts)
    w.file_store = LocalFileStore(storage_root)
    w.analyzer = analyzer

    w.stage = EquivalencyStage(w.courses, w.equivalencies, w.catalog, w.cases, w.rules, clock)
    w.snapshot_loader = CaseSnapshotLoader(w.cases, w.identities, w.courses, w.decision_repo, w.syllabus_repo, w.packet_repo, w.match_repo, w.equivalencies)
    w.status_stage = StatusStage(w.snapshot_loader, w.status_repo, w.catalog, w.rules, w.templates, w.guarded, clock)
    w.staff_dir = StaffDirectory(w.rules)
    w.posting_stage = PostingStage(w.snapshot_loader, w.status_repo, w.cases, w.catalog, w.equivalencies, w.rules, w.staff_dir, w.templates, w.guarded, clock)
    w.request_stage = SyllabusRequestStage(w.courses, w.syllabus_repo, w.equivalencies, w.catalog, w.cases, w.templates, w.guarded)
    w.reviewer = DocumentReviewer(analyzer, w.documents, w.cases, w.courses, w.rules, w.stage, w.request_stage, w.templates, w.guarded, clock,
                                  w.status_stage, w.llm_usage)
    w.verifier = DecisionVerifier(w.packet_repo, dec_opts)
    w.facts_builder = FactsBuilder(w.identities, DbCaseDirectory(w.cases), mail_opts, w.verifier, w.staff_dir)
    w.syllabus_intake = SyllabusIntake(w.syllabus_repo, w.courses, w.documents, w.cases, w.templates, w.guarded)
    w.make_matching_stage = lambda m: MatchingStage(w.courses, w.syllabus_repo, w.documents, w.file_store, w.bu_syllabi, w.equivalencies, w.rules,
                                                    w.match_repo, w.cases, m, w.llm_usage)
    w.matching_stage = w.make_matching_stage(matcher)
    w.decision_capture = DecisionCapture(w.packet_repo, w.decision_repo, w.courses, w.cases, w.identities, w.catalog, w.rules, w.equivalencies, w.documents,
                                         w.syllabus_repo, w.templates, w.guarded, interpreter, w.status_stage, w.llm_usage, mail_opts)
    w.info_answer_stage = InfoAnswerStage(w.courses, w.cases, w.info_repo, w.documents, w.templates, w.guarded, info_dispatcher or packets or NoPackets())
    w.make_packet_stage = lambda: PacketStage(w.courses, w.match_repo, w.syllabus_repo, w.documents, w.file_store, w.bu_syllabi, w.catalog, w.info_repo,
                                              w.packet_repo, w.identities, w.cases, w.equivalencies, w.templates, w.guarded, mail_opts, dec_opts)
    w.processor = MessageProcessor(gateway, w.facts_builder, w.processed, w.folders, w.cases, w.identities, w.templates, w.documents, w.file_store, w.guarded,
                                   w.reviewer, w.syllabus_intake, w.matching_stage, packets or NoPackets(), w.decision_capture, w.info_answer_stage,
                                   w.status_stage, w.posting_stage, clock)
    w.make_reminders = lambda c: SyllabusReminders(w.syllabus_repo, w.cases, w.identities, w.rules, w.templates, w.guarded, c)
    return w
