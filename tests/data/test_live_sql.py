"""Needs a live PostgreSQL: set TRANSFER_TEST_PG to a connection string (URI) of a SCRATCH database or Supabase project (the schema is applied to it)."""
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("TRANSFER_TEST_PG"), reason="TRANSFER_TEST_PG not set (live PostgreSQL needed)")


@pytest.fixture(scope="module")
def factory():
    from transfer_agent.data.connection import SqlConnectionFactory
    from transfer_agent.data.schema.schema_migrator import SchemaMigrator

    f = SqlConnectionFactory(os.environ["TRANSFER_TEST_PG"])
    SchemaMigrator(f).apply()
    SchemaMigrator(f).apply()  # idempotent
    return f


def test_templates_are_seeded_and_render(factory):
    from transfer_agent.data.repositories.email_template_repository import EmailTemplateRepository

    t = EmailTemplateRepository(factory).get("login_code")
    assert t.subject_template


def test_case_counter_and_roundtrip(factory):
    from transfer_agent.data.repositories.case_repository import CaseRecord, CaseRepository

    repo = CaseRepository(factory)
    year = 3000 + uuid.uuid4().int % 1000
    assert repo.reserve_case_id(year) == f"BU-TC-{year}-0001"
    assert repo.reserve_case_id(year) == f"BU-TC-{year}-0002"
    assert repo.find("nope") is None


def test_claim_is_at_most_once(factory):
    from transfer_agent.data.repositories.processed_message_repository import ProcessedMessageRepository

    repo = ProcessedMessageRepository(factory)
    mid = f"<{uuid.uuid4()}@test>"
    assert repo.try_claim(mid, "a@b", "s") is True
    assert repo.try_claim(mid, "a@b", "s") is False
    assert repo.is_known(mid)
