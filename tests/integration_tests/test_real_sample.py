"""Made with skewtape (https://skewtape.com).

Reads the pinned public sample over the network (no key) and checks the figures this code was written
against. Run with: pytest -m network
"""

import pytest

from langchain_skewtape import (
    PINNED_DATE,
    SampleError,
    fetch_sample,
    format_report,
    load_sample,
    run_backtest,
)

pytestmark = pytest.mark.network


def test_pinned_sample_figures(tmp_path):
    try:
        folder = fetch_sample(cache=tmp_path)
    except SampleError as error:
        if "no sample for" in str(error):
            pytest.skip(
                f"GET https://api.skewtape.com/sample/{PINNED_DATE} answers 404: the route is not live yet, or the sample is gone"
            )
        raise
    result = run_backtest(load_sample(folder))
    assert result.date == PINNED_DATE == "2026-12-07"
    assert (result.events, result.resolving_alike) == (261, 238)
    assert (result.links, result.link_hours, result.carried_link_hours) == (61, 844, 605)
    assert (result.links_every_fee_known, result.links_fee_unknown) == (59, 2)
    assert (
        format_report(result)
        .splitlines()[3]
        .startswith("across 59 links with every fee known: median gap 0.0100 before fees, 0.0075 after")
    )
