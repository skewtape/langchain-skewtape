"""Made with skewtape (https://skewtape.com).

Reads the pinned public sample over the network (no key) and checks the figures this code was written
against. Run with: pytest -m network. Skipped, with its reason, until GET /sample/{date} is live.
"""

import pytest

from langchain_skewtape import PINNED_DATE, fetch_sample, format_report, load_sample, run_backtest

pytestmark = [pytest.mark.network, pytest.mark.usefixtures("live_sample_route")]


def test_pinned_sample_figures(tmp_path):
    result = run_backtest(load_sample(fetch_sample(cache=tmp_path)))
    assert result.date == PINNED_DATE == "2026-12-07"
    assert (result.events, result.resolving_alike) == (261, 238)
    assert (result.links, result.link_hours, result.carried_link_hours) == (61, 844, 605)
    assert (result.links_every_fee_known, result.links_fee_unknown) == (59, 2)
    assert (
        format_report(result)
        .splitlines()[3]
        .startswith("across 59 links with every fee known: median gap 0.0100 before fees, 0.0075 after")
    )
