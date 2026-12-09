"""Made with skewtape (https://skewtape.com). The live feed tool and helpers, on the SDK's own Stream over a fake
connection: what arrived, the bounds, the filters sent, and the feed's errors as answers."""

import json
import time

from fake_api import HELLO, SUBSCRIBED, FakeFeedClient, trade

from langchain_skewtape import SkewtapeWatchFeedTool, collect_feed, stream_feed


def test_the_tool_stops_at_max_messages_and_returns_them():
    client = FakeFeedClient([HELLO, SUBSCRIBED, trade(101), trade(102), trade(103)])
    out = json.loads(
        SkewtapeWatchFeedTool(client=client).invoke({"topics": ["trades"], "max_messages": 2, "seconds": 5})
    )
    assert (out["count"], out["stopped"]) == (2, "max_messages")
    assert [m["seq"] for m in out["messages"]] == [101, 102]
    assert client.connection.closed.is_set(), "the stream is closed after"


def test_the_tool_stops_after_its_seconds_with_what_arrived_and_closes_the_connection():
    client = FakeFeedClient([HELLO, SUBSCRIBED, trade(101)])
    started = time.monotonic()
    out = json.loads(SkewtapeWatchFeedTool(client=client).invoke({"topics": ["trades"], "seconds": 0.3}))
    assert (out["count"], out["stopped"]) == (1, "seconds")
    # A feed connection left open would hold one of the account's connections: the call closes it, at once.
    assert client.connection.closed.is_set()
    assert time.monotonic() - started < 3


def test_the_filters_are_the_subscription():
    client = FakeFeedClient([HELLO, SUBSCRIBED, trade(101)])
    SkewtapeWatchFeedTool(client=client).invoke(
        {
            "topics": ["trades", "markets"],
            "venues": ["kalshi"],
            "markets": [{"venue": "kalshi", "market_id": "KXTEST-RAIN-26NOV03"}],
            "events": ["st_evt_00412"],
            "max_messages": 1,
        }
    )
    sent = client.connection.sent[0]
    assert sent["op"] == "subscribe"
    assert sent["topics"] == ["trades", "markets"]
    assert sent["venues"] == ["kalshi"]
    assert sent["markets"] == [{"venue": "kalshi", "market_id": "KXTEST-RAIN-26NOV03"}]
    assert sent["events"] == ["st_evt_00412"]
    assert client.options["max_reconnects"] == 2, "an unreachable feed ends the call with its reason"


def test_a_plan_without_the_feed_is_an_answer():
    error = {
        "op": "error",
        "code": "plan_no_feed",
        "message": "The feed needs the builder plan.",
        "plan": "builder",
    }
    out = SkewtapeWatchFeedTool(client=FakeFeedClient([HELLO, error])).invoke(
        {"topics": ["trades"], "seconds": 5}
    )
    assert out.startswith("error plan_required"), out


def test_a_refused_key_and_a_blocked_venue_are_answers():
    for code, start in (("unauthorized", "error unauthorized"), ("venue_blocked", "error blocked")):
        error = {"op": "error", "code": code, "message": "No."}
        out = SkewtapeWatchFeedTool(client=FakeFeedClient([HELLO, error])).invoke(
            {"topics": ["trades"], "seconds": 5}
        )
        assert out.startswith(start), out


def test_the_bounds_of_one_call():
    tool = SkewtapeWatchFeedTool(client=FakeFeedClient([HELLO]))
    assert tool.invoke({"topics": ["trades"], "seconds": 61}).startswith("error invalid_input: seconds")
    assert tool.invoke({"topics": ["trades"], "max_messages": 101}).startswith(
        "error invalid_input: max_messages"
    )
    assert tool.invoke({"topics": ["prices"]}).startswith("error invalid_input: topics")
    assert tool.invoke({"topics": []}).startswith("error invalid_input: topics")


def test_collect_feed_caps_what_code_asks_for():
    client = FakeFeedClient([HELLO, SUBSCRIBED] + [trade(101 + i) for i in range(150)])
    messages, why = collect_feed(client.stream(["trades"]), seconds=5, max_messages=1000)
    assert (len(messages), why) == (100, "max_messages")


def test_stream_feed_is_the_sdk_stream_for_a_developer():
    client = FakeFeedClient([HELLO, SUBSCRIBED, trade(101)])
    with stream_feed(["trades"], client=client, venues=["kalshi"]) as stream:
        assert next(iter(stream))["seq"] == 101
    assert client.options["venues"] == ["kalshi"]
