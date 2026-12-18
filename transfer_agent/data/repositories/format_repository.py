"""Port of FormatRepository.cs: remembered transcript templates (table transcript_formats, linked to institutions).
Holds layout only, never student data."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from transfer_agent.data.connection import SqlConnectionFactory, map_row, map_rows

_SELECT = """SELECT f.format_id AS FormatId, f.institution_id AS InstitutionId, i.name AS InstitutionName, f.fingerprint AS Fingerprint,
                                           f.status AS Status, f.calendar AS Calendar, f.signature_json AS SignatureJson, f.times_seen AS TimesSeen, f.times_flagged AS TimesFlagged
                                    FROM transcript_formats f JOIN institutions i ON i.institution_id = f.institution_id"""

_CALENDARS = ("semester", "quarter", "trimester", "other")


@dataclass(frozen=True, slots=True)
class _Row:
    format_id: int
    institution_id: str
    institution_name: str
    fingerprint: str
    status: str
    calendar: str | None
    signature_json: str
    times_seen: int
    times_flagged: int


def serialize_signature(signature) -> str:
    """FormatSignature -> JSON with snake_case property names (System.Text.Json SnakeCaseLower)."""
    import dataclasses

    return json.dumps(dataclasses.asdict(signature), separators=(",", ":"))


def deserialize_signature(text: str):
    """JSON (snake_case, names matched case-insensitively) -> FormatSignature."""
    from transfer_agent.domain.formats.format_signature import FormatSignature

    d = {k.lower(): v for k, v in json.loads(text).items()}
    return FormatSignature(
        column_headers=list(d.get("column_headers") or []),
        credit_label=d.get("credit_label"),
        term_style=d.get("term_style"),
        grade_style=d.get("grade_style"),
        page_columns=int(d.get("page_columns") or 0),
        multi_page=bool(d.get("multi_page")),
        notes=d.get("notes"),
    )


def _normalize(name: str | None) -> str:
    from transfer_agent.domain.formats.format_matcher import normalize

    return normalize(name)


def _to_stored(r: _Row):
    from transfer_agent.domain.formats.format_signature import StoredFormat

    return StoredFormat(r.format_id, r.institution_id, r.institution_name, r.fingerprint, r.status, r.calendar,
                        deserialize_signature(r.signature_json), r.times_seen, r.times_flagged)


def known_calendar(c: str | None) -> str | None:
    return c.lower() if c is not None and c.lower() in _CALENDARS else None


class FormatRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get_all(self) -> list["StoredFormat"]:  # noqa: F821
        return [_to_stored(r) for r in map_rows(_Row, self._f.query(_SELECT + " ORDER BY f.format_id"))]

    def get(self, format_id: int):
        row = self._f.query_one(_SELECT + " WHERE f.format_id = @formatId", {"formatId": format_id})
        return None if row is None else _to_stored(map_row(_Row, row))

    def find_or_create_institution(self, name: str) -> tuple[str, str]:
        """An unseen school gets an unverified institution row (plan R5b); a known one, matched by normalised name, is reused.
        Returns (id, name)."""
        wanted = _normalize(name)
        with self._f.session() as s:
            for r in s.query("SELECT institution_id AS id, name AS name FROM institutions"):
                if _normalize(r["name"]) == wanted:
                    return r["id"], r["name"]
            inst_id = "I-" + hashlib.sha256(wanted.encode("utf-8")).hexdigest()[:8]
            # a concurrent worker may have created it first: ON CONFLICT DO NOTHING
            s.execute("INSERT INTO institutions (institution_id, name, profile_status) VALUES (@id, @name, 'unverified') ON CONFLICT (institution_id) DO NOTHING",
                      {"id": inst_id, "name": name.strip()})
            return inst_id, name.strip()

    def insert(self, institution_id: str, fingerprint: str, signature, calendar: str | None, first_sha256: str | None, model: str | None):
        """Remembers a new template. If the same fingerprint was stored meanwhile, that row is returned instead."""
        with self._f.session() as s:
            new_id = s.scalar(
                """INSERT INTO transcript_formats (institution_id, fingerprint, calendar, signature_json, first_sha256, model)
              VALUES (@institutionId, @fingerprint, @calendar, @json, @firstSha256, @model)
              ON CONFLICT DO NOTHING RETURNING format_id""",
                {"institutionId": institution_id, "fingerprint": fingerprint, "calendar": known_calendar(calendar),
                 "json": serialize_signature(signature), "firstSha256": first_sha256, "model": model})
            if new_id is None:  # the same fingerprint was stored meanwhile: return that row
                row = s.query_one(_SELECT + " WHERE f.fingerprint = @fingerprint", {"fingerprint": fingerprint})
                return _to_stored(map_row(_Row, row))
        return self.get(int(new_id))

    def touch(self, format_id: int, flagged: bool) -> None:
        """Seen again. ``flagged`` records that the parse needed a person, so a format that starts misbehaving shows up in the counts."""
        self._f.execute(
            "UPDATE transcript_formats SET times_seen = times_seen + 1, times_flagged = times_flagged + @f, last_seen = now() WHERE format_id = @formatId",
            {"formatId": format_id, "f": 1 if flagged else 0})

    def set_status(self, format_id: int, status: str, calendar: str | None, by: str) -> None:
        """Staff confirm (or retire) a format. Only a verified format's calendar is ever trusted."""
        self._f.execute(
            """UPDATE transcript_formats SET status = @status, calendar = COALESCE(@calendar::text, calendar),
                     confirmed_by = @by, confirmed_at = now() WHERE format_id = @formatId""",
            {"formatId": format_id, "status": status, "calendar": known_calendar(calendar), "by": by})

    def delete_for_institutions(self, institution_names) -> None:
        """Removes the remembered formats of the named institutions, and those institutions too when nothing else refers to them.
        The institutions BU, NEU and NYU are never touched."""
        wanted = {_normalize(n) for n in institution_names}
        with self._f.session() as s:
            ids = [r["id"] for r in s.query("SELECT institution_id AS id, name AS name FROM institutions")
                   if _normalize(r["name"]) in wanted and r["id"].startswith("I-")]
            if not ids:
                return
            s.execute("DELETE FROM transcript_formats WHERE institution_id IN @ids", {"ids": ids})
            s.execute(
                """DELETE FROM institutions WHERE institution_id IN @ids
              AND NOT EXISTS (SELECT 1 FROM catalog_courses c WHERE c.institution_id = institutions.institution_id)
              AND NOT EXISTS (SELECT 1 FROM courses c WHERE c.institution_id = institutions.institution_id)
              AND NOT EXISTS (SELECT 1 FROM equivalency_official e WHERE e.institution_id = institutions.institution_id)""", {"ids": ids})
