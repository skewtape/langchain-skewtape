"""Made with skewtape (https://skewtape.com).

The README's result block is the tool's output on the pinned sample, so the docs cannot drift. Run with:
pytest -m network. Skipped, with its reason, until GET /sample/{date} is live.
"""

from pathlib import Path

import pytest

from langchain_skewtape import SkewtapeBacktestTool

pytestmark = [pytest.mark.network, pytest.mark.usefixtures("live_sample_route")]


def test_the_readme_block_is_the_tool_output():
    readme = (Path(__file__).parents[2] / "README.md").read_text()
    block = readme.split("```text\n", 1)[1].split("\n```", 1)[0]
    assert SkewtapeBacktestTool().invoke({}) == block
