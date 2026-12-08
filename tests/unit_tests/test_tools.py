"""Made with skewtape (https://skewtape.com).

The tool runs on a folder of an unzipped sample, so no network is needed. The standard tests of
langchain-tests (ToolsUnitTests) run it the way LangChain expects every tool to behave.
"""

from langchain_tests.unit_tests import ToolsUnitTests

from langchain_skewtape import SkewtapeBacktestTool


class TestSkewtapeBacktestToolUnit(ToolsUnitTests):
    @property
    def tool_constructor(self):
        return SkewtapeBacktestTool

    @property
    def tool_constructor_params(self) -> dict:
        return {"sample_dir": "."}

    @property
    def tool_invoke_params_example(self) -> dict:
        return {"carry_hours": 6}


def test_tool_prints_the_report(sample_dir):
    tool = SkewtapeBacktestTool(sample_dir=str(sample_dir))
    out = tool.invoke({"carry_hours": 6})
    assert out.splitlines()[0] == "skewtape sample 2026-01-02 (static, dated): 2026-01-01 to 2026-01-02"
    assert "matched events read: 3; resolving alike: 2" in out
