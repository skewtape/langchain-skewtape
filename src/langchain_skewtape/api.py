"""What every API tool shares: the client on the user's own key, errors an agent can act on, JSON output and
the cap on how many rows one call returns.

Made with skewtape (https://skewtape.com): prediction-market data for builders.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import enum
import json
from collections.abc import Callable, Iterable
from fractions import Fraction
from typing import Any

from langchain_core.tools import BaseTool, ToolException
from pydantic import ConfigDict, Field, SecretStr, ValidationError
from skewtape import (
    AuthenticationError,
    BacktestError,
    BlockedError,
    ConfigurationError,
    ForbiddenPlanError,
    InvalidQuoteInputError,
    InvalidRequestError,
    NotFoundError,
    QuotaExceededError,
    QuoteError,
    RateLimitError,
    RuleMismatchError,
    ServerError,
    Skewtape,
    SkewtapeError,
    VenueUnreachableError,
)

# Rows one call returns unless asked, and the most it ever returns: an agent narrows its filters instead of
# paging the whole API.
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def error_text(exc: BaseException) -> str:
    """One sentence an agent can act on, starting with "error <code>:", never a stack trace."""
    message = getattr(exc, "message", None) or str(exc)
    if isinstance(exc, ForbiddenPlanError):
        text = f"error plan_required: this needs the {exc.plan or 'a higher'} plan ({message})"
        return text + (f"; upgrade at {exc.upgrade_url}" if exc.upgrade_url else "")
    if isinstance(exc, BlockedError):
        reason = exc.block_reason_code or "blocked"
        return f"error blocked: skewtape does not serve this data here ({reason}): {message}"
    if isinstance(exc, AuthenticationError):
        return f"error unauthorized: the API key was refused ({message}); check SKEWTAPE_API_KEY"
    if isinstance(exc, ConfigurationError) and message.startswith("no API key"):
        return "error unauthorized: no API key; set SKEWTAPE_API_KEY or pass api_key"
    if isinstance(exc, QuotaExceededError):
        text = "error quota_exceeded: the plan's monthly quota is used up"
        text += f" until {exc.resets_at}" if exc.resets_at else ""
        return text + (f"; upgrade at {exc.upgrade_url}" if exc.upgrade_url else "")
    if isinstance(exc, RateLimitError):
        wait = exc.retry_after if exc.retry_after is not None else 1
        return f"error rate_limited: too many requests; retry after {wait:g} s"
    if isinstance(exc, NotFoundError):
        return f"error not_found: {message}"
    if isinstance(exc, RuleMismatchError):
        return f"error rule_mismatch: {message}; pass allow_rule_mismatch=true to quote anyway"
    if isinstance(exc, VenueUnreachableError):
        return f"error venue_unreachable: {message}"
    if isinstance(exc, (InvalidRequestError, InvalidQuoteInputError, ConfigurationError, ValueError)):
        return f"error invalid_input: {message}"
    if isinstance(exc, BacktestError):
        return f"error backtest_error ({exc.code or 'backtest'}): {message}"
    if isinstance(exc, ServerError):
        request = f" (request {exc.request_id})" if exc.request_id else ""
        return f"error server_error: skewtape could not answer{request}; try again later"
    if isinstance(exc, QuoteError):
        return f"error quote_error: {message}"
    if isinstance(exc, SkewtapeError):
        return f"error {exc.code or 'skewtape_error'}: {message}"
    return f"error: {type(exc).__name__}: {message}"


def validation_text(exc: ValidationError) -> str:
    """A tool's input that does not fit its schema, as one line."""
    parts = [f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['msg']}" for e in exc.errors()]
    return "error invalid_input: " + "; ".join(parts)


def plain(value: Any) -> Any:
    """A JSON-ready copy of an SDK value: its models' to_dict, dataclasses, times and fractions."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, enum.Enum):
        return plain(value.value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, Fraction):
        return str(value)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return plain(to_dict())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [plain(v) for v in value]
    return str(value)


def as_json(value: Any) -> str:
    return json.dumps(plain(value), separators=(",", ":"), ensure_ascii=False)


def capped(limit: int | None) -> int:
    """The rows a call returns: the default when none is given, never above MAX_LIMIT."""
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(int(limit), MAX_LIMIT))


def page(fetch: Callable[[int], Iterable[Any]], limit: int | None) -> str:
    """At most limit rows, as {"count", "more", "items"}. One row more is asked for, so "more" says whether
    the filters left rows out: the agent narrows them rather than paging on."""
    n = capped(limit)
    rows = list(fetch(n + 1))
    return as_json({"count": min(len(rows), n), "more": len(rows) > n, "items": rows[:n]})


class SkewtapeApiTool(BaseTool):
    """A tool that reads skewtape's API with the user's own key: api_key, a client, or SKEWTAPE_API_KEY.

    Its errors come back as the tool's answer ("error <code>: ..."), so an agent can act on them.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    api_key: SecretStr | None = Field(default=None, exclude=True)
    client: Any = Field(default=None, exclude=True)
    handle_tool_error: bool = True
    handle_validation_error: Any = validation_text

    def sk(self) -> Skewtape:
        """The client, built on first use from api_key or SKEWTAPE_API_KEY."""
        if self.client is None:
            self.client = Skewtape(api_key=self.api_key.get_secret_value() if self.api_key else None)
        return self.client

    def _run(self, **kwargs: Any) -> str:
        # Each tool's own call(...) takes its schema's fields; it is looked up here, not declared on this class,
        # so each tool keeps its own signature.
        call: Callable[..., str] = getattr(self, "call")  # noqa: B009
        try:
            return call(**kwargs)
        except ToolException:
            raise
        except Exception as exc:  # noqa: BLE001 - every failure is the agent's answer, never a stack trace
            raise ToolException(error_text(exc)) from None
