"""Made with skewtape (https://skewtape.com).

LangChain's standard integration tests for a tool, beside the unit tests, on the pinned sample over the
network. Run with: pytest -m network. Skipped, with its reason, until GET /sample/{date} is live.
"""

import pytest
from langchain_tests.integration_tests import ToolsIntegrationTests

from langchain_skewtape import SkewtapeBacktestTool

pytestmark = [pytest.mark.network, pytest.mark.usefixtures("live_sample_route")]


class TestSkewtapeBacktestToolIntegration(ToolsIntegrationTests):
    @property
    def tool_constructor(self):
        return SkewtapeBacktestTool

    @property
    def tool_constructor_params(self) -> dict:
        return {}

    @property
    def tool_invoke_params_example(self) -> dict:
        return {"carry_hours": 6}
