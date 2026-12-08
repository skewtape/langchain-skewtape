"""Made with skewtape (https://skewtape.com). The closed forms below are worked by hand."""

import math
from datetime import UTC, datetime

import pandas as pd
import pytest
from fixture import build_sample

from langchain_skewtape.backtest import _links, format_report, load_sample, run_backtest

# E1: Kalshi Yes 0.40 (its No 0.60), Polymarket Yes 0.45 and No 0.55.
#   Yes on Kalshi plus No on Polymarket: 0.95 (the cheaper): gap 0.05.
#   Fees: Kalshi 0.07 x 0.40 x 0.60 = 0.0168; Polymarket 0.05 x 0.55 x 0.45 = 0.012375.
#   After fees: 0.95 + 0.0168 + 0.012375 = 0.979175 (the other combination costs 1.079175): gap 0.020825.
GAP = 0.05
GAP_AFTER = 1 - (0.95 + 0.07 * 0.40 * 0.60 + 0.05 * 0.55 * 0.45)


def test_counts_and_gaps(sample_dir):
    result = run_backtest(load_sample(sample_dir))
    assert (result.date, result.period_from, result.period_to) == ("2026-01-02", "2026-01-01", "2026-01-02")
    assert result.events == 3
    assert result.resolving_alike == 2
    # Three traded hours, then six carried: nine link hours for each of E1 and E3.
    assert result.links == 2
    assert result.link_hours == 18
    assert result.carried_link_hours == 12
    # E3's Polymarket category has no fee row: its after-fee figures are left empty, never zero.
    assert result.links_every_fee_known == 1
    assert result.links_fee_unknown == 1
    assert result.median_gap == pytest.approx(GAP)
    assert result.median_gap_after_fees == pytest.approx(GAP_AFTER)


def test_by_link_names_the_unknown_fee(sample_dir):
    by_link = run_backtest(load_sample(sample_dir)).by_link.set_index("event_id")
    assert by_link.loc["E1", "venues"] == "kalshi / polymarket"
    assert by_link.loc["E1", "hours"] == 9
    assert by_link.loc["E1", "carried_hours"] == 6
    assert by_link.loc["E1", "fee_unknown"] == ""
    assert by_link.loc["E3", "fee_unknown"] == "polymarket"
    assert by_link.loc["E3", "median_gap"] == pytest.approx(GAP)
    assert by_link.loc["E3", "median_gap_after_fees"] != by_link.loc["E3", "median_gap_after_fees"]  # NaN
    assert "E2" not in by_link.index  # does not resolve alike


def test_no_carry_counts_traded_hours_only(sample_dir):
    result = run_backtest(load_sample(sample_dir), carry_hours=0)
    assert result.link_hours == 6
    assert result.carried_link_hours == 0


def test_report_lines(sample_dir):
    lines = format_report(run_backtest(load_sample(sample_dir))).splitlines()
    assert lines == [
        "skewtape sample 2026-01-02 (static, dated): 2026-01-01 to 2026-01-02",
        "matched events read: 3; resolving alike: 2",
        "links resolving alike with common hours: 2; hours: 18 (12 with a carried price)",
        "across 1 links with every fee known: median gap 0.0500 before fees, 0.0208 after (1 links with a fee unknown, left out)",
    ]


def test_a_market_past_its_close_keeps_no_carried_price(tmp_path):
    folder = build_sample(tmp_path / "closing", close_at=datetime(2026, 1, 1, 5, tzinfo=UTC))
    # Hours 3 and 4 are before the close and carried; hour 5 on is past it: five hours for each of two links.
    assert run_backtest(load_sample(folder)).link_hours == 10


def test_a_fee_row_that_starts_late_leaves_the_after_fee_figures_empty(tmp_path):
    # Polymarket's row starts at hour 1: hour 0 has no fee, so the link's after-fee figure is empty, not the
    # median of the hours that have one.
    folder = build_sample(tmp_path / "late", fee_from=datetime(2026, 1, 1, 1, tzinfo=UTC))
    result = run_backtest(load_sample(folder))
    by_link = result.by_link.set_index("event_id")
    assert by_link.loc["E1", "fee_unknown"] == "polymarket"
    assert math.isnan(by_link.loc["E1", "median_gap_after_fees"])
    assert result.links_every_fee_known == 0


# A "*" fee row (Polymarket, 3%) prices the markets whose category has no row of its own, and no others.
STAR_GAP_AFTER = 1 - (0.95 + 0.07 * 0.40 * 0.60 + 0.03 * 0.55 * 0.45)


def test_a_star_fee_row_prices_only_the_markets_without_a_row_of_their_own(tmp_path):
    folder = build_sample(tmp_path / "star", star_fee=True)
    by_link = run_backtest(load_sample(folder)).by_link.set_index("event_id")
    # E1 keeps its own "sports" row; E3's "unlisted" category falls to the "*" row.
    assert by_link.loc["E1", "median_gap_after_fees"] == pytest.approx(GAP_AFTER)
    assert by_link.loc["E3", "fee_unknown"] == ""
    assert by_link.loc["E3", "median_gap_after_fees"] == pytest.approx(STAR_GAP_AFTER)


def test_a_withheld_venue_keeps_its_fees_unknown_even_with_a_star_row(tmp_path):
    # The manifest masks Polymarket's fee_category, so its hours cannot be matched to a row: the "*" row must
    # not stand in for them, or every hour would carry a fee the sample never showed.
    folder = build_sample(tmp_path / "withheld", star_fee=True, withhold="polymarket")
    result = run_backtest(load_sample(folder))
    by_link = result.by_link.set_index("event_id")
    assert by_link.loc["E1", "fee_unknown"] == "polymarket"
    assert by_link.loc["E3", "fee_unknown"] == "polymarket"
    assert math.isnan(by_link.loc["E1", "median_gap_after_fees"])
    assert result.links_every_fee_known == 0
    assert result.links_fee_unknown == 2


def test_an_event_with_a_null_resolution_equal_does_not_resolve_alike(tmp_path):
    # E4 has E1's prices and a null resolution_equal: it is read, but it is not counted as resolving alike
    # and its link is left out. A null must not read as True.
    folder = build_sample(tmp_path / "null", null_event=True)
    result = run_backtest(load_sample(folder))
    assert result.events == 4
    assert result.resolving_alike == 2
    assert result.links == 2
    assert result.link_hours == 18
    assert "E4" not in result.by_link["event_id"].to_list()


def test_two_members_whose_joined_names_are_equal_still_make_a_link():
    # Venue "a" with market "bc" and venue "ab" with market "c" both join to "abc": compared as one string
    # neither sorts before the other and the link is lost. They are compared as (venue, market_id).
    ts = pd.Timestamp("2026-01-01", tz="UTC")
    row = {"event_id": "E", "ts": ts, "yes": 0.4, "no": 0.6, "fee_yes": 0.0, "fee_no": 0.0, "traded": True}
    prices = pd.DataFrame(
        [{**row, "venue": "a", "market_id": "bc"}, {**row, "venue": "ab", "market_id": "c"}]
    )
    events = pd.DataFrame({"event_id": ["E"], "resolution_equal": [True]})
    links = _links(prices, events)
    assert len(links) == 1
    assert (links["venue_i"].iloc[0], links["venue_j"].iloc[0]) == ("a", "ab")
