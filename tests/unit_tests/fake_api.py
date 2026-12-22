"""skewtape's API and live feed, faked, for the unit tests: no network, no key.

Made with skewtape (https://skewtape.com). The responses in api_data/ have the shapes of the SDK's documented
sample responses, with made-up questions, rules and ids.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import httpx
from skewtape import Skewtape, Stream

DATA = Path(__file__).parent / "api_data"


def body(name: str) -> Any:
    return json.loads((DATA / f"{name}.json").read_text())


BUNDLES = {
    "bundles": [
        {
            "id": "skewtape-history-2026-11",
            "name": "History snapshot 2026-11",
            "description": "The History snapshot (made up for tests).",
            "files": [{"path": "fills/2026-11.parquet", "bytes": 1024, "sha256": "0" * 64}],
        }
    ],
    "locked_bundles": [{"name": "deltas", "description": "Monthly deltas.", "plan": "pro"}],
}
DOWNLOAD_URL = {
    "url": "https://files.example/history/fills/2026-11.parquet?sig=test",
    "expires_at": "2026-11-14T16:00:00Z",
}

# Each error the API answers, as its status and envelope.
ERRORS = {
    "forbidden_plan": (
        403,
        {"code": "forbidden_plan", "message": "This requires the builder plan.", "plan": "builder"},
    ),
    "blocked": (
        403,
        {"code": "blocked", "message": "Not served here.", "block_reason_code": "licence_undecided"},
    ),
    "unauthorized": (401, {"code": "unauthorized", "message": "Invalid API key."}),
    "rate_limited": (429, {"code": "rate_limited", "message": "Too many requests."}),
    "quota_exceeded": (
        429,
        {"code": "quota_exceeded", "message": "Monthly quota used.", "resets_at": "2026-12-01T00:00:00Z"},
    ),
    "invalid_request": (400, {"code": "invalid_request", "message": "q must be 1 to 100 characters."}),
    "not_found": (404, {"code": "not_found", "message": "No such market."}),
    "server_error": (500, {"code": "internal", "message": "Internal error."}),
}


class FakeApi:
    """The API on a mock transport: each path answers its fixture, or every request the error set."""

    def __init__(
        self,
        error: str | None = None,
        repeat: int = 1,
        markets: list[dict[str, Any]] | None = None,
        quote: dict[str, Any] | None = None,
    ):
        self.error = error
        self.repeat = repeat  # each list's rows repeated, to have more rows than a limit
        self.markets = markets  # the markets the list answers, in place of the fixture's
        self.quote = quote  # the quote context answered, in place of the fixture's
        self.requests: list[httpx.Request] = []

    def _list(self, name: str) -> dict[str, Any]:
        data = body(name)
        if name == "markets" and self.markets is not None:
            data = {**data, "data": self.markets}
        return {**data, "data": data["data"] * self.repeat, "next_cursor": None}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error:
            status, envelope = ERRORS[self.error]
            headers = {"Retry-After": "7"} if self.error == "rate_limited" else {}
            return httpx.Response(
                status, json={"error": {"request_id": "req-test", **envelope}}, headers=headers
            )
        path = request.url.path
        routes = {
            "/v1/venues": lambda: body("venues"),
            "/v1/markets": lambda: self._list("markets"),
            "/v1/matched_events": lambda: self._list("matched_events"),
            "/v1/fills": lambda: self._list("fills"),
            "/v1/candles": lambda: self._list("candles"),
            "/v1/resolutions": lambda: self._list("resolutions"),
            "/v1/fees": lambda: self._list("fees"),
            "/v1/bundles": lambda: BUNDLES,
        }
        if path in routes:
            return httpx.Response(200, json=routes[path]())
        if path.startswith("/v1/markets/"):
            return httpx.Response(200, json=body("markets")["data"][0])
        if path.startswith("/v1/matched_events/"):
            return httpx.Response(200, json=body("matched_event"))
        if path.startswith("/v1/quote-context/"):
            return httpx.Response(200, json=self.quote or body("quote_context"))
        if path.startswith("/v1/downloads/") and request.method == "POST":
            # The API knows a bundle by its id, not by its name.
            if path.split("/")[3] not in {b["id"] for b in BUNDLES["bundles"]}:
                return httpx.Response(
                    404, json={"error": {"code": "not_found", "message": "No such bundle."}}
                )
            return httpx.Response(200, json=DOWNLOAD_URL)
        return httpx.Response(404, json={"error": {"code": "not_found", "message": f"no route {path}"}})

    def client(self) -> Skewtape:
        http = httpx.Client(base_url="https://api.skewtape.com", transport=httpx.MockTransport(self.handler))
        sk = Skewtape(api_key="test-key", httpx_client=http, max_retries=0, sleep=lambda s: None)
        # The quote reads venue books with its own client: Polymarket's answers, Kalshi's is down.
        sk.quote.venue_client = httpx.Client(transport=httpx.MockTransport(book))
        return sk

    def params(self, path: str) -> dict[str, str]:
        """The query of the last request to path."""
        return dict(next(r for r in reversed(self.requests) if r.url.path == path).url.params)


def book(request: httpx.Request) -> httpx.Response:
    if request.url.host == "clob.polymarket.com":
        levels = [{"price": "0.45", "size": "500"}]
        return httpx.Response(
            200, json={"asks": levels, "bids": [{"price": "0.44", "size": "500"}], "min_order_size": "5"}
        )
    return httpx.Response(503)


class FakeConnection:
    """A feed connection: it sends frames, then waits until closed."""

    def __init__(self, frames: list[dict[str, Any]]):
        self.frames = list(frames)
        self.sent: list[dict[str, Any]] = []
        self.closed = threading.Event()

    def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    def recv(self) -> str:
        if self.frames:
            return json.dumps(self.frames.pop(0))
        self.closed.wait(10)
        raise OSError("closed")

    def close(self) -> None:
        self.closed.set()


class FakeFeedClient:
    """A client whose stream reads a fake connection: the SDK's own Stream, on frames a test gives."""

    def __init__(self, frames: list[dict[str, Any]]):
        self.connection = FakeConnection(frames)
        self.options: dict[str, Any] = {}

    def stream(self, topics: list[str], **options: Any) -> Stream:
        self.options = {"topics": topics, **options}
        return Stream(
            url="wss://feed.test/v1/feed",
            api_key="test-key",
            user_agent="test",
            topics=topics,
            venues=options.get("venues"),
            markets=options.get("markets"),
            events=options.get("events"),
            max_reconnects=options.get("max_reconnects"),
            connect=lambda url, headers, timeout: self.connection,
            sleep=lambda seconds: None,
        )


def trade(seq: int) -> dict[str, Any]:
    payload = {
        "venue": "polymarket",
        "tx_hash": f"0x{seq:064x}",
        "log_index": 1,
        "price": "0.45",
        "size": "10",
    }
    return {
        "op": "event",
        "topic": "trades",
        "kind": "trade",
        "seq": seq,
        "venue": "polymarket",
        "payload": payload,
    }


HELLO = {"op": "hello", "seq": 100}
SUBSCRIBED = {"op": "subscribed", "topics": ["trades"]}
