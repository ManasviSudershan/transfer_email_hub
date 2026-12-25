"""Replaces AzureOpenAiOptions.cs. Config section `Anthropic` (keys: ApiKey, Model, MaxTokens, ...)."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(slots=True)
class ClaudeOptions:
    api_key: str = ""
    backend: str = "api"                   # "api" = Anthropic API (needs ApiKey + credit); "cli" = local Claude Code CLI (subscription login); "sambanova" = SambaNova API (ApiKey = SambaNova key, Model e.g. gpt-oss-120b)
    cli_path: str = ""                    # claude executable for backend "cli" (empty = PATH, then the VS Code extension)
    model: str = "claude-haiku-5-5"
    max_tokens: int = 8192                 # output cap for the transcript parser (large transcripts); others use less
    max_retries: int = 5                   # anthropic SDK retries rate limit / overload (429, 529, 5xx) with backoff
    timeout_seconds: float = 120.0
    base_url: str | None = None
    # Pricing placeholders (USD per 1M tokens) for llm_usage cost metrics. Claude Haiku list prices are NOT verified here:
    # replace them in config or in rule_settings (llm.price_*).
    price_input_per_1m: Decimal = Decimal("1.00")
    price_cached_per_1m: Decimal = Decimal("0.10")
    price_output_per_1m: Decimal = Decimal("5.00")
    retirement_date: str | None = None

    @classmethod
    def from_config(cls, config: Mapping[str, Any] | None) -> "ClaudeOptions":
        """`config` is the whole settings dict (with an `Anthropic` section) or the section itself."""
        cfg: Mapping[str, Any] = config or {}
        section = cfg.get("Anthropic", cfg)
        d = cls()

        def get(key: str, default: Any) -> Any:
            v = section.get(key)
            return default if v in (None, "") else v

        return cls(
            api_key=str(get("ApiKey", d.api_key)),
            backend=str(get("Backend", d.backend)).lower(),
            cli_path=str(get("CliPath", d.cli_path)),
            model=str(get("Model", d.model)),
            max_tokens=int(get("MaxTokens", d.max_tokens)),
            max_retries=int(get("MaxRetries", d.max_retries)),
            timeout_seconds=float(get("TimeoutSeconds", d.timeout_seconds)),
            base_url=get("BaseUrl", d.base_url),
            price_input_per_1m=Decimal(str(get("PriceInputPer1M", d.price_input_per_1m))),
            price_cached_per_1m=Decimal(str(get("PriceCachedPer1M", d.price_cached_per_1m))),
            price_output_per_1m=Decimal(str(get("PriceOutputPer1M", d.price_output_per_1m))),
            retirement_date=get("RetirementDate", d.retirement_date),
        )
