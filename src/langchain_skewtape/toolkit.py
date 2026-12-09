"""SkewtapeToolkit: every skewtape tool an agent can use, on one client and the user's own key.

Made with skewtape (https://skewtape.com): prediction-market data for builders.
"""

from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool, BaseToolkit
from pydantic import ConfigDict, Field, SecretStr
from skewtape import Skewtape

from langchain_skewtape.api_tools import (
    SkewtapeCandlesTool,
    SkewtapeDownloadUrlTool,
    SkewtapeFeesTool,
    SkewtapeFillsTool,
    SkewtapeGetMarketTool,
    SkewtapeGetMatchedEventTool,
    SkewtapeListBundlesTool,
    SkewtapeMatchedEventsTool,
    SkewtapeQuoteTool,
    SkewtapeResolutionsTool,
    SkewtapeSearchMarketsTool,
    SkewtapeTradesBacktestTool,
    SkewtapeVenuesTool,
)
from langchain_skewtape.feed import SkewtapeWatchFeedTool
from langchain_skewtape.tools import SkewtapeBacktestTool

API_TOOLS = (
    SkewtapeVenuesTool,
    SkewtapeSearchMarketsTool,
    SkewtapeGetMarketTool,
    SkewtapeMatchedEventsTool,
    SkewtapeGetMatchedEventTool,
    SkewtapeFillsTool,
    SkewtapeCandlesTool,
    SkewtapeResolutionsTool,
    SkewtapeFeesTool,
    SkewtapeQuoteTool,
    SkewtapeListBundlesTool,
    SkewtapeDownloadUrlTool,
    SkewtapeTradesBacktestTool,
    SkewtapeWatchFeedTool,
)


class SkewtapeToolkit(BaseToolkit):
    """skewtape's prediction-market data API and live feed as LangChain tools.

        toolkit = SkewtapeToolkit()  # the key from SKEWTAPE_API_KEY, or SkewtapeToolkit(api_key=...)
        tools = toolkit.get_tools()

    The tools share one client (pass client= to give your own). The sample backtest needs no key; the others
    use the account's plan, and a call the plan does not allow answers which plan it needs.

    skewtape_download_url is left out unless allow_download_links=True: the signed link it answers lets anyone
    who holds it fetch the account's paid files, so an agent gets it only when you ask for it."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    api_key: SecretStr | None = Field(default=None, exclude=True)
    client: Any = Field(default=None, exclude=True)
    sample_dir: str | None = None
    allow_download_links: bool = False

    def get_tools(self) -> list[BaseTool]:
        if self.client is None and self.api_key is not None:
            self.client = Skewtape(api_key=self.api_key.get_secret_value())
        tools: list[BaseTool] = [
            tool(api_key=self.api_key, client=self.client)
            for tool in API_TOOLS
            if self.allow_download_links or tool is not SkewtapeDownloadUrlTool
        ]
        tools.append(SkewtapeBacktestTool(sample_dir=self.sample_dir))
        return tools
