"""Port of Services/OutcomeDerivation.cs: derives learning outcomes for BU catalog courses with the model and stores them."""
from __future__ import annotations

import json

from transfer_agent.agents.outcome_deriver import OutcomeDeriver
from transfer_agent.data.repositories.catalog_repository import CatalogRepository


def run(repo: CatalogRepository, deriver: OutcomeDeriver, force: bool) -> None:
    courses = repo.get_bu_courses(only_missing_outcomes=not force)
    in_tok = out_tok = 0

    for c in courses:
        d = deriver.derive(c.code, c.title, c.description, c.prerequisites)
        repo.save_outcomes(c.code, json.dumps(d.outcomes, separators=(",", ":")))
        in_tok += d.input_tokens
        out_tok += d.output_tokens
        print(f"{c.code}: {len(d.outcomes)} outcomes")

    print(f"Derived outcomes for {len(courses)} courses; tokens in/out {in_tok}/{out_tok}")


class OutcomeDerivation:
    """Static-class style access: OutcomeDerivation.run(repo, deriver, force)."""

    run = staticmethod(run)
