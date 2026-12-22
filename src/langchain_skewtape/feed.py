"""The live feed: a tool that reads it for a bounded time, and plain helpers for developers.

Made with skewtape (https://skewtape.com): prediction-market data for builders.

The feed (Builder and Pro plans) is skewtape's WebSocket, read through the SDK's sk.stream, which sends the key,
subscribes and reconnects by itself. An agent cannot hold a socket open, so the tool listens for at most
`seconds`, or until `max_messages` arrived, then closes the stream and returns what came.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Literal

from pydantic import BaseModel, Field
from skewtape import Skewtape, Stream

from langchain_skewtape.api import SkewtapeApiTool, as_json

TOPICS = ("markets", "trades", "resolutions", "matched_events", "event_spread")
Topic = Literal["markets", "trades", "resolutions", "matched_events", "event_spread"]
MAX_SECONDS = 60.0
MAX_MESSAGES = 100


def stream_feed(
    topics: list[str],
    *,
    api_key: str | None = None,
    client: Skewtape | None = None,
    venues: list[str] | None = None,
    markets: list[dict[str, str]] | None = None,
    events: list[str] | None = None,
    resume_from: int | None = None,
) -> Stream:
    """The SDK's live stream itself, for a developer's own loop; close() it when done.

    with stream_feed(["trades"], venues=["polymarket"]) as stream:
        for message in stream:
            ...
    """
    sk = client or Skewtape(api_key=api_key)
    return sk.stream(list(topics), venues=venues, markets=markets, events=events, resume_from=resume_from)


def collect_feed(
    stream: Stream,
    *,
    seconds: float = 10.0,
    max_messages: int = 20,
) -> tuple[list[dict[str, Any]], str]:
    """Read an open stream for at most seconds, or until max_messages arrived, then close it.

    Returns the messages and why it stopped: "max_messages", "seconds", or "closed" (the feed ended). An error
    the feed raises (a plan without the feed, a bad key) is raised here."""
    seconds = min(max(float(seconds), 0.0), MAX_SECONDS)
    max_messages = min(max(int(max_messages), 1), MAX_MESSAGES)
    messages: list[dict[str, Any]] = []
    failure: list[BaseException] = []
    full = threading.Event()

    def read() -> None:
        try:
            for message in stream:
                messages.append(message)
                if len(messages) >= max_messages:
                    full.set()
                    return
        except BaseException as exc:  # noqa: BLE001 - raised again in the caller's thread
            failure.append(exc)

    reader = threading.Thread(target=read, name="skewtape-feed", daemon=True)
    started = time.monotonic()
    reader.start()
    reader.join(seconds)
    stream.close()
    reader.join(5.0)
    if failure:
        raise failure[0]
    if full.is_set():
        why = "max_messages"
    elif time.monotonic() - started >= seconds:
        why = "seconds"
    else:
        why = "closed"
    return messages[:max_messages], why


class FeedMarket(BaseModel):
    venue: str
    market_id: str


class WatchFeedInput(BaseModel):
    topics: list[Topic] = Field(
        min_length=1, description="Feed topics: markets, trades, resolutions, matched_events, event_spread."
    )
    venues: list[str] | None = Field(default=None, description="Only these venues.")
    markets: list[FeedMarket] | None = Field(default=None, description="Only these markets.")
    events: list[str] | None = Field(default=None, description="Only these matched events.")
    seconds: float = Field(
        default=10, gt=0, le=MAX_SECONDS, description=f"How long to listen, up to {MAX_SECONDS:g} s."
    )
    max_messages: int = Field(
        default=20, ge=1, le=MAX_MESSAGES, description=f"Stop after this many messages, up to {MAX_MESSAGES}."
    )


class SkewtapeWatchFeedTool(SkewtapeApiTool):
    """Listen to skewtape's live feed for a short, bounded time and return what arrived."""

    name: str = "skewtape_watch_feed"
    description: str = (
        "Listen to skewtape's live feed (Builder and Pro plans) for up to 60 seconds and return the messages that "
        "arrived: new trades, market changes, resolutions, matched events or event spreads, filtered by venue, "
        "market or event. Stops at max_messages."
    )
    args_schema: type[BaseModel] = WatchFeedInput

    def call(
        self,
        topics: list[str],
        venues: list[str] | None = None,
        markets: list[Any] | None = None,
        events: list[str] | None = None,
        seconds: float = 10,
        max_messages: int = 20,
    ) -> str:
        filters = [m.model_dump() if isinstance(m, BaseModel) else dict(m) for m in markets or []]
        # Two failed connections in a row end the call with the reason, rather than an empty answer.
        stream = self.sk().stream(
            list(topics), venues=venues, markets=filters or None, events=events, max_reconnects=2
        )
        messages, why = collect_feed(stream, seconds=seconds, max_messages=max_messages)
        return as_json({"count": len(messages), "stopped": why, "messages": messages})
