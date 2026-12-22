"""Made with skewtape (https://skewtape.com). Every API tool on a fake transport: its answer, its request, the
cap on rows, and each error the API answers, as text an agent can act on. No network, no key."""

import json

import pytest
from fake_api import ERRORS, FakeApi, body
from langchain_tests.unit_tests import ToolsUnitTests

from langchain_skewtape import (
    API_TOOLS,
    MAX_LIMIT,
    SkewtapeCandlesTool,
    SkewtapeDownloadUrlTool,
    SkewtapeFeesTool,
    SkewtapeFillsTool,
    SkewtapeGetMarketTool,
    SkewtapeGetMatchedEventTool,
    SkewtapeListBundlesTool,
    SkewtapeMatchedEventsTool,
    SkewtapeQuoteTool,
    SkewtapeResolutionsTool,
    SkewtapeSearchMarketsTool,
    SkewtapeToolkit,
    SkewtapeTradesBacktestTool,
    SkewtapeVenuesTool,
    SkewtapeWatchFeedTool,
)

TRADE = {
    "venue": "polymarket",
    "market_id": "0x8b2e5f0c4d7a19e3b6f2c8a0d4e7b1f39c5a2d8e6b0f4c7a1d9e3b5f8c2a6d40",
    "token_id": "yes",
    "side": "buy",
    "ts": "2026-11-02T12:00:00Z",
    "size": 10,
    "price": 0.45,
}

# Each HTTP tool, an input it takes, and what its answer must hold.
CASES = {
    SkewtapeVenuesTool: ({}, "polymarket"),
    SkewtapeSearchMarketsTool: (
        {"q": "rain", "venue": "kalshi", "status": ["open"], "limit": 5},
        "Testville",
    ),
    SkewtapeGetMarketTool: ({"venue": "kalshi", "market_id": "KXTEST-RAIN-26NOV03"}, "KXTEST-RAIN-26NOV03"),
    SkewtapeMatchedEventsTool: ({"resolution_equal": True, "same_day": True, "limit": 5}, "st_evt_00412"),
    SkewtapeGetMatchedEventTool: ({"event_id": "st_evt_00412"}, "Testville"),
    SkewtapeFillsTool: ({"since": "2026-11-01T00:00:00Z", "venue": "polymarket", "leg": "taker"}, "tx_hash"),
    SkewtapeCandlesTool: (
        {"res": "1h", "since": "2026-11-01T00:00:00Z", "event_id": "st_evt_00412"},
        "close",
    ),
    SkewtapeResolutionsTool: ({"venue": "kalshi", "market_ids": ["KXTEST-RAIN-26NOV03"]}, "resolved"),
    SkewtapeFeesTool: ({"venue": "kalshi"}, "quadratic"),
    SkewtapeQuoteTool: (
        {"event_id": "st_evt_00412", "outcome": "yes", "side": "buy", "size": 10},
        "polymarket",
    ),
    SkewtapeListBundlesTool: ({}, "skewtape-history-2026-11"),
    SkewtapeDownloadUrlTool: (
        {"bundle": "skewtape-history-2026-11", "path": "fills/2026-11.parquet"},
        "expires_at",
    ),
    SkewtapeTradesBacktestTool: (
        {"trades": [TRADE], "history": "none", "as_of": "2026-11-20T00:00:00Z", "on_missing_fee": "zero"},
        "totals",
    ),
}


@pytest.mark.parametrize("tool_class", list(CASES), ids=lambda c: c.__name__)
def test_each_tool_answers_json_from_the_api(tool_class):
    args, holds = CASES[tool_class]
    api = FakeApi()
    out = tool_class(client=api.client()).invoke(args)
    assert not out.startswith("error"), out
    json.loads(out)
    assert holds in out
    assert api.requests, "the tool asked the API"


@pytest.mark.parametrize("error", list(ERRORS))
@pytest.mark.parametrize("tool_class", list(CASES), ids=lambda c: c.__name__)
def test_each_error_is_an_answer_the_agent_can_act_on(tool_class, error):
    args, _ = CASES[tool_class]
    out = tool_class(client=FakeApi(error=error).client()).invoke(args)
    expected = {
        "forbidden_plan": "error plan_required: this needs the builder plan",
        "blocked": "error blocked: skewtape does not serve this data here (licence_undecided)",
        "unauthorized": "error unauthorized: the API key was refused",
        "rate_limited": "error rate_limited: too many requests; retry after 7 s",
        "quota_exceeded": "error quota_exceeded: the plan's monthly quota is used up until 2026-12-01",
        "invalid_request": "error invalid_input: q must be 1 to 100 characters",
        "not_found": "error not_found: No such market",
        "server_error": "error server_error: skewtape could not answer (request req-test)",
    }[error]
    assert out.startswith(expected), out
    assert "Traceback" not in out


def test_a_list_returns_at_most_its_limit_and_says_when_there_is_more():
    api = FakeApi(repeat=3)  # 6 markets on the server
    out = json.loads(SkewtapeSearchMarketsTool(client=api.client()).invoke({"limit": 4}))
    assert (out["count"], out["more"], len(out["items"])) == (4, True, 4)
    assert api.params("/v1/markets")["limit"] == "5", "one row more than the limit is asked for"
    out = json.loads(SkewtapeSearchMarketsTool(client=FakeApi().client()).invoke({"limit": 4}))
    assert (out["count"], out["more"]) == (2, False)


def test_the_default_is_20_rows_and_no_call_returns_more_than_the_cap():
    api = FakeApi()
    SkewtapeFeesTool(client=api.client()).invoke({})
    assert api.params("/v1/fees")["limit"] == "21"
    tool = SkewtapeFeesTool(client=api.client())
    tool.call(limit=100_000)  # past the schema, as code could call it
    assert api.params("/v1/fees")["limit"] == str(MAX_LIMIT + 1)
    assert (
        SkewtapeFeesTool(client=api.client())
        .invoke({"limit": MAX_LIMIT + 1})
        .startswith("error invalid_input: limit")
    )


def test_the_filters_reach_the_api():
    api = FakeApi()
    SkewtapeSearchMarketsTool(client=api.client()).invoke(
        {"q": "rain", "venue": "kalshi", "status": ["open", "closed"]}
    )
    sent = api.requests[-1].url.params
    assert (sent["q"], sent["venue"], sent.get_list("status")) == ("rain", "kalshi", ["open", "closed"])
    SkewtapeResolutionsTool(client=api.client()).invoke({"venue": "kalshi", "market_ids": ["A", "B"]})
    assert api.requests[-1].url.params.get_list("market_id") == ["A", "B"]
    SkewtapeFillsTool(client=api.client()).invoke(
        {"since": "2026-11-01T00:00:00Z", "event_id": "st_evt_00412"}
    )
    assert api.params("/v1/fills")["event_id"] == "st_evt_00412"


def test_the_quote_reads_the_books_and_names_the_venue_it_could_not_reach():
    out = json.loads(SkewtapeQuoteTool(client=FakeApi().client()).invoke(CASES[SkewtapeQuoteTool][0]))
    assert out["plan"] == "venue"
    assert [leg["venue"] for leg in out["legs"]] == ["polymarket"]
    assert [(s["venue"], s["reason"]) for s in out["skipped"]] == [("kalshi", "venue_unreachable")]


def _member(venue: str, market_id: str, names: list[str], event_names: list[str]) -> dict:
    """A quote context member whose outcomes are names, mapped to the event's event_names, on the fixture's
    Polymarket tokens."""
    base = next(m for m in body("quote_context")["members"] if m["venue"] == "polymarket")
    tokens = [{**t, "label": n} for t, n in zip(base["tokens"], names, strict=True)]
    return {
        **base,
        "venue": venue,
        "market_id": market_id,
        "tokens": tokens,
        "outcome_map": dict(zip(names, event_names, strict=True)),
    }


def _context(*members: dict) -> dict:
    return {**body("quote_context"), "members": list(members)}


POLYMARKET_ID = "0x8b2e5f0c4d7a19e3b6f2c8a0d4e7b1f39c5a2d8e6b0f4c7a1d9e3b5f8c2a6d40"
LIMITLESS_ID = "0xabababababababababababababababababababababababababababababababab"


def test_the_quote_takes_a_polymarket_first_event_by_its_team_names():
    # The first active member names the outcomes: the teams, as Polymarket labels them.
    teams = ["Northside", "Southside"]
    context = _context(
        _member("polymarket", POLYMARKET_ID, teams, teams),
        _member("limitless", LIMITLESS_ID, ["Yes", "No"], teams),
    )
    tool = SkewtapeQuoteTool(client=FakeApi(quote=context).client())
    out = json.loads(
        tool.invoke({"event_id": "st_evt_00412", "outcome": "Northside", "side": "buy", "size": 10})
    )
    assert [leg["venue"] for leg in out["legs"]] == ["polymarket"]


def test_the_quote_takes_a_limitless_first_event_by_its_labels():
    context = _context(
        _member("limitless", LIMITLESS_ID, ["Yes", "No"], ["Yes", "No"]),
        _member("polymarket", POLYMARKET_ID, ["1", "2"], ["Yes", "No"]),
    )
    tool = SkewtapeQuoteTool(client=FakeApi(quote=context).client())
    out = json.loads(tool.invoke({"event_id": "st_evt_00412", "outcome": "Yes", "side": "buy", "size": 10}))
    assert [leg["venue"] for leg in out["legs"]] == ["polymarket"]
    # A name the event does not use is an answer naming the ones it does.
    out = tool.invoke({"event_id": "st_evt_00412", "outcome": "yes", "side": "buy", "size": 10})
    assert out.startswith("error invalid_input:"), out
    assert "Yes, No" in out


def test_the_backtest_replays_the_trades_it_is_given():
    out = json.loads(
        SkewtapeTradesBacktestTool(client=FakeApi().client()).invoke(CASES[SkewtapeTradesBacktestTool][0])
    )
    assert len(out["trades"]) == 1
    assert out["as_of"].startswith("2026-11-20")


def test_the_backtest_takes_at_most_50_trades():
    out = SkewtapeTradesBacktestTool(client=FakeApi().client()).invoke({"trades": [TRADE] * 51})
    assert out.startswith("error invalid_input: trades")


def test_no_key_is_an_answer_too(monkeypatch):
    monkeypatch.delenv("SKEWTAPE_API_KEY", raising=False)
    assert SkewtapeVenuesTool().invoke({}).startswith("error unauthorized: no API key; set SKEWTAPE_API_KEY")


def test_a_bad_input_is_an_answer_not_an_exception():
    out = SkewtapeCandlesTool(client=FakeApi().client()).invoke(
        {"res": "5m", "since": "2026-11-01T00:00:00Z"}
    )
    assert out.startswith("error invalid_input: res")


def test_an_unexpected_failure_is_named_without_a_stack_trace():
    class Broken:
        def venues(self):
            raise RuntimeError("socket gone")

    assert SkewtapeVenuesTool(client=Broken()).invoke({}) == "error: RuntimeError: socket gone"


def test_the_toolkit_has_every_tool_on_one_client_and_no_order_tool():
    api = FakeApi()
    client = api.client()
    tools = SkewtapeToolkit(client=client, allow_download_links=True).get_tools()
    names = [t.name for t in tools]
    assert names == [c.model_fields["name"].default for c in API_TOOLS] + ["skewtape_backtest_across_venues"]
    assert len(set(names)) == len(names) == 15
    assert all(getattr(t, "client", client) is client for t in tools)
    assert not [n for n in names if any(w in n for w in ("route", "order", "place", "sign"))]
    assert SkewtapeWatchFeedTool in API_TOOLS


def test_download_links_are_left_out_unless_allowed():
    # A signed link lets anyone who holds it fetch a paid file: the toolkit gives the tool only when asked.
    names = [t.name for t in SkewtapeToolkit(client=FakeApi().client()).get_tools()]
    assert "skewtape_download_url" not in names
    assert "skewtape_list_bundles" in names
    assert len(names) == 14
    allowed = [
        t.name for t in SkewtapeToolkit(client=FakeApi().client(), allow_download_links=True).get_tools()
    ]
    assert "skewtape_download_url" in allowed


def test_a_bundle_is_asked_for_by_its_id_not_its_name():
    tool = SkewtapeDownloadUrlTool(client=FakeApi().client())
    assert tool.invoke({"bundle": "History snapshot 2026-11", "path": "fills/2026-11.parquet"}).startswith(
        "error not_found"
    )
    assert "bundle's id" in tool.args_schema.model_fields["bundle"].description
    assert "skewtape-history-2026-11" in tool.description


def test_the_toolkit_takes_a_key():
    tools = SkewtapeToolkit(api_key="test-key").get_tools()
    assert tools[0].client is tools[1].client is not None


# LangChain's standard unit tests, for each tool.
EXAMPLES = {cls: args for cls, (args, _) in CASES.items()} | {
    SkewtapeWatchFeedTool: {"topics": ["trades"], "venues": ["kalshi"], "seconds": 5, "max_messages": 10}
}
for _cls, _example in EXAMPLES.items():
    _name = f"Test{_cls.__name__}Standard"
    globals()[_name] = type(
        _name,
        (ToolsUnitTests,),
        {
            "tool_constructor": property(lambda self, c=_cls: c),
            "tool_constructor_params": property(lambda self: {"api_key": "test-key"}),
            "tool_invoke_params_example": property(lambda self, e=_example: e),
        },
    )
