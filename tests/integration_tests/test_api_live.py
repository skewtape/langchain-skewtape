"""Made with skewtape (https://skewtape.com).

The toolkit on skewtape's live API with a real key: skipped unless SKEWTAPE_API_KEY is set. Run with:
SKEWTAPE_API_KEY=... pytest -m network tests/integration_tests/test_api_live.py

What a plan does not include answers "error plan_required" (or "error blocked" where the data policy withholds a
venue): that is a correct answer, so those tests accept it.
"""

import datetime as dt
import json
import os

import pytest

from langchain_skewtape import SkewtapeToolkit

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not os.environ.get("SKEWTAPE_API_KEY"), reason="needs SKEWTAPE_API_KEY (a real key)"),
]
PLAN_OR_POLICY = ("error plan_required", "error blocked")


@pytest.fixture(scope="module")
def tools():
    return {t.name: t for t in SkewtapeToolkit(allow_download_links=True).get_tools()}


def answer(out: str, allowed: tuple[str, ...] = ()) -> dict | None:
    if allowed and out.startswith(allowed):
        return None
    assert not out.startswith("error"), out
    return json.loads(out)


def test_venues_and_markets(tools):
    assert answer(tools["skewtape_venues"].invoke({}))["count"] > 0
    markets = answer(tools["skewtape_search_markets"].invoke({"status": ["open"], "limit": 3}))
    assert markets["count"] <= 3
    first = markets["items"][0]
    one = answer(
        tools["skewtape_get_market"].invoke({"venue": first["venue"], "market_id": first["market_id"]})
    )
    assert one["market_id"] == first["market_id"]


def test_matched_events_and_their_history(tools):
    events = answer(tools["skewtape_matched_events"].invoke({"limit": 2}), PLAN_OR_POLICY)
    if events is None:
        pytest.skip("this key's plan has no matched events")
    event_id = events["items"][0]["event_id"]
    assert answer(tools["skewtape_get_matched_event"].invoke({"event_id": event_id}))["event_id"] == event_id
    since = (dt.datetime.now(dt.UTC) - dt.timedelta(days=2)).isoformat()
    for name, args in (
        ("skewtape_fills", {"since": since, "event_id": event_id, "limit": 5}),
        ("skewtape_candles", {"res": "1h", "since": since, "event_id": event_id, "limit": 5}),
    ):
        out = answer(tools[name].invoke(args), PLAN_OR_POLICY)
        assert out is None or out["count"] <= 5
    # The quote reads the venues' order books from this machine: only where that is allowed, by name.
    if os.environ.get("SKEWTAPE_LIVE_QUOTE") == "1":
        quote = tools["skewtape_quote"].invoke(
            {"event_id": event_id, "outcome": "yes", "side": "buy", "size": 1}
        )
        assert not quote.startswith("error:"), (
            quote
        )  # a named error (venue_unreachable, rule_mismatch) is an answer


def test_resolutions_fees_and_bundles(tools):
    resolutions = answer(tools["skewtape_resolutions"].invoke({"limit": 3}), PLAN_OR_POLICY)
    assert resolutions is None or resolutions["count"] <= 3
    assert answer(tools["skewtape_fees"].invoke({"limit": 3}))["count"] <= 3
    bundles = answer(tools["skewtape_list_bundles"].invoke({}), PLAN_OR_POLICY)
    if bundles and bundles["items"] and bundles["items"][0]["files"]:
        bundle = bundles["items"][0]
        url = answer(
            tools["skewtape_download_url"].invoke(
                {"bundle": bundle["id"], "path": bundle["files"][0]["path"]}
            )
        )
        assert url["url"].startswith("https://")


def test_watch_feed_for_five_seconds(tools):
    out = answer(
        tools["skewtape_watch_feed"].invoke({"topics": ["trades"], "seconds": 5, "max_messages": 5}),
        PLAN_OR_POLICY,
    )
    assert out is None or out["count"] <= 5
