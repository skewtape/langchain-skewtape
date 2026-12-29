"""Made with skewtape (https://skewtape.com).

Reads the pinned public sample over the network (no key) and checks the figures this code was written
against. Run with: pytest -m network.
"""

import pytest

from langchain_skewtape import PINNED_DATE, fetch_sample, format_report, load_sample, run_backtest

pytestmark = pytest.mark.network


def test_pinned_sample_figures():
    result = run_backtest(load_sample(fetch_sample()))
    assert result.date == PINNED_DATE == "2026-12-22"
    assert (result.events, result.resolving_alike) == (292, 282)
    assert (result.links, result.link_hours, result.carried_link_hours) == (23, 256, 225)
    assert (result.links_every_fee_known, result.links_fee_unknown) == (22, 1)
    assert (
        format_report(result)
        .splitlines()[3]
        .startswith("across 22 links with every fee known: median gap 0.0110 before fees, 0.0077 after")
    )
