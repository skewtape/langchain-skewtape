"""Made with skewtape (https://skewtape.com). The script that records the README's answers from the live API,
run here on the fake API: what it keeps, what it drops, and where it writes."""

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest
from fake_api import HELLO, SUBSCRIBED, FakeApi, FakeFeedClient, body, trade

from langchain_skewtape import SkewtapeToolkit

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("record_answers", ROOT / "scripts" / "record_answers.py")
record_answers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(record_answers)
NOW = dt.datetime(2026, 12, 9, 10, 30, tzinfo=dt.UTC)


def recorded(api: FakeApi, with_quote: bool = True):
    tools = {t.name: t for t in SkewtapeToolkit(client=api.client()).get_tools()}
    tools["skewtape_watch_feed"].client = FakeFeedClient([HELLO, SUBSCRIBED, trade(101), trade(102)])
    return record_answers.record(tools, NOW, with_quote=with_quote)


def test_the_block_is_dated_and_holds_each_call():
    block, calls = recorded(FakeApi())
    assert block.startswith(record_answers.START) and block.endswith(record_answers.END)
    assert "Recorded on 09 Dec 2026 at 10:30 UTC" in block
    names = [name for name, _, _ in calls]
    assert names == [
        "skewtape_venues",
        "skewtape_search_markets",
        "skewtape_matched_events",
        "skewtape_candles",
        "skewtape_quote",
        "skewtape_watch_feed",
    ]
    answers = {name: answer for name, _, answer in calls}
    assert answers["skewtape_venues"] == {"count": 1, "venues": ["polymarket"]}
    assert answers["skewtape_quote"]["plan"] == "venue"
    assert answers["skewtape_watch_feed"]["kinds"] == ["trade", "trade"]


def test_only_ids_are_kept_from_a_row_that_is_not_kalshi():
    block, calls = recorded(FakeApi())
    markets = {name: answer for name, _, answer in calls}["skewtape_search_markets"]
    by_venue = {m["venue"]: m for m in markets["items"]}
    assert by_venue["kalshi"]["question"] == "Will it rain in Testville on 3 Nov 2026?"
    assert "question" not in by_venue["polymarket"]
    assert "Example City" not in block


def test_an_error_is_kept_as_it_came():
    block, calls = recorded(FakeApi(error="forbidden_plan"))
    assert calls[1][2].startswith("error plan_required: this needs the builder plan")
    assert "skewtape_candles" not in block, "no event, so no candles or quote"


def test_write_replaces_only_the_block_between_the_markers():
    readme = (ROOT / "README.md").read_text()
    block, _ = recorded(FakeApi())
    out = record_answers.write(readme, block)
    assert out.count(record_answers.START) == out.count(record_answers.END) == 1
    head = readme.split(record_answers.START)[0]
    tail = readme.split(record_answers.END)[1]
    assert out.startswith(head) and out.endswith(tail)
    assert "Recorded on 09 Dec 2026" in out
    json_blocks = [b.split("```", 1)[0] for b in out.split("```json\n")[1:]]
    for text in json_blocks[:6]:
        json.loads(text)


def test_the_quote_is_left_out_unless_asked_for():
    # It reads the venues' order books from the machine that runs the script.
    block, calls = recorded(FakeApi(), with_quote=False)
    assert "skewtape_quote" not in [name for name, _, _ in calls]
    assert "skewtape_quote" not in block


def test_write_refuses_a_readme_without_its_markers_once_each():
    block, _ = recorded(FakeApi(), with_quote=False)
    for readme in ("no markers here", block + "\n" + block, record_answers.START + " only the start"):
        with pytest.raises(SystemExit, match="once each"):
            record_answers.write(readme, block)


def kalshi_market(question: str, market_id: str) -> dict:
    market = next(m for m in body("markets")["data"] if m["venue"] == "kalshi")
    return {**market, "question": question, "market_id": market_id}


def test_a_question_that_breaks_the_copy_rules_is_not_shown():
    markets = [
        kalshi_market("Will the Testville team win the cup?", "KXTEST-CUP"),
        kalshi_market("Will it rain in Testville on 3 Nov 2026?", "KXTEST-RAIN"),
        kalshi_market("Will it snow in Testville on 4 Nov 2026?", "KXTEST-SNOW"),
    ]
    block, calls = recorded(FakeApi(markets=markets), with_quote=False)
    shown = {name: answer for name, _, answer in calls}["skewtape_search_markets"]["items"]
    assert [m["market_id"] for m in shown] == ["KXTEST-RAIN", "KXTEST-SNOW"]
    assert record_answers.copy_problems(block) == []


def test_when_every_question_breaks_them_the_markets_are_shown_by_id():
    markets = [
        kalshi_market("Who will win?", "KXTEST-A"),
        kalshi_market("Best odds \u2014 today", "KXTEST-B"),
    ]
    block, calls = recorded(FakeApi(markets=markets), with_quote=False)
    shown = {name: answer for name, _, answer in calls}["skewtape_search_markets"]["items"]
    assert [m["market_id"] for m in shown] == ["KXTEST-A", "KXTEST-B"]
    assert all("question" not in m for m in shown)
    assert record_answers.copy_problems(block) == []


def test_the_copy_rules_catch_inflections_and_dashes_and_write_refuses_them():
    text = "Odds of a WIN; winners won; signals \u2013 edge \u00b7 arbitrage, Euros, an LLM, AI-powered; tips"
    assert record_answers.copy_problems(text) == sorted(
        [
            "odds",
            "win",
            "winners",
            "won",
            "signals",
            "\u2013",
            "edge",
            "\u00b7",
            "arbitrage",
            "euros",
            "llm",
            "ai-powered",
            "tips",
        ]
    )
    assert record_answers.copy_problems("Will it rain? window, wine, pinned, edgeless") == []
    with pytest.raises(SystemExit, match="copy rules"):
        record_answers.check("a block where someone will win")
    record_answers.check("a clean block")
