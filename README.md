# langchain-skewtape

Prediction-market data for builders. A [LangChain](https://docs.langchain.com) tool, made with [skewtape](https://skewtape.com), that backtests across venues on a free, dated sample.

When two venues list the same event and their markets resolve alike, a Yes on one and a No on the other pay one dollar together. The tool measures how far those two prices stray from one dollar, hour by hour, before and after each venue's taker fee.

On the sample of 7 Dec 2026: 61 links across venues, 844 hours, and a median gap of 1.00¢ before fees and 0.75¢ after.

It reads one static, dated sample of one past week. No key, no account, no live prices.

```text
skewtape sample 2026-12-07 (static, dated): 2026-11-30 to 2026-12-07
matched events read: 261; resolving alike: 238
links resolving alike with common hours: 61; hours: 844 (605 with a carried price)
across 59 links with every fee known: median gap 0.0100 before fees, 0.0075 after (2 links with a fee unknown, left out)
```

## Run it in five minutes

You need Python 3.11 or later. The tool needs no model key to run.

```bash
pip install langchain-skewtape
python -c "from langchain_skewtape import SkewtapeBacktestTool; print(SkewtapeBacktestTool().invoke({}))"
```

The first call downloads the sample (8 MB) once, checks its sha256 and each file's checksum, and reads it. The second call reads the saved copy, kept in `~/.cache/langchain-skewtape` (under `$XDG_CACHE_HOME` when that is set), after checking that it is still the one its zip held.

To read a sample you unzipped yourself, of any date, download it and point the tool at the folder. This one is the newest sample, which needs no key:

```bash
curl -L -o sample.zip https://api.skewtape.com/sample/latest
unzip sample.zip
python -c "from langchain_skewtape import SkewtapeBacktestTool; print(SkewtapeBacktestTool(sample_dir='skewtape-sample-DATE').invoke({}))"
```

Use the folder name `unzip` made for `skewtape-sample-DATE`. It prints that sample's own date and figures, so they differ from the block above.

Dependencies: `langchain-core`, `pandas`, `pyarrow`. The notebook in `examples/` adds `jupyter`.

From a checkout: `pip install .` in this folder.

## Use it in an agent

The tool is a plain LangChain tool, so it goes where any tool goes. The agent needs a chat model and your own key for it:

```python
from langchain.agents import create_agent
from langchain_skewtape import SkewtapeBacktestTool

agent = create_agent(model="anthropic:claude-sonnet-5-5", tools=[SkewtapeBacktestTool()])
result = agent.invoke(
    {"messages": [{"role": "user", "content": "How far do two venues stray from one dollar on this sample?"}]}
)
print(result["messages"][-1].content)
```

`examples/backtest_across_venues.ipynb` runs the same steps, with the table of links.

## What it measures

- **Link:** two members of one matched event, on different venues.
- **Gap:** one dollar less the cheaper of Yes on one and No on the other, in dollars per contract. The gap after fees adds each venue's taker fee, from the sample's fee schedule.
- **Carried price:** in an hour with no trade, a token keeps its last close for up to 6 hours. The report counts those hours apart. `carry_hours=0` reads traded hours only.
- **A fee unknown** leaves that link's after-fee figures empty. It is never counted as zero.

It is notebook 01 of the skewtape sample, as a function. The code is `src/langchain_skewtape/backtest.py`.

## Limits

- **One week.** The sample covers seven days and about 260 matched events. That is too short to draw a rule about the market from.
- **Hourly candles.** Orders and depth are not in the sample, so the gap is a measure of closing prices, not of what a fill would have paid.
- **Fees from the schedule,** not from each fill. A venue rounds each order's fee, so a real fill can differ by a fraction of a cent.
- **The date is pinned.** The code pins the sample of 2026-12-07 and its sha256, and that sample is kept for good. Other dates stay unless withdrawn: when one is gone, `fetch_sample` says so, and `newest_sample_date()` tells you the newest. Pass a date and its sha256 to use another.
- **Rate limits.** The sample needs none: one download from `api.skewtape.com/sample/{date}`. Live data is a different product and needs a key and a plan, see [skewtape.com](https://skewtape.com). Nothing here uses it.
- **Licence of the data.** The code is MIT. The sample keeps its own licence: personal and research use. It ships in the zip as `LICENSE.md`, with `ATTRIBUTION.md`.

## Tests

```bash
pip install pytest langchain-tests
pytest                 # unit tests, no network
pytest -m network      # reads the pinned sample over the network
```

The network tests read the pinned sample once (8 MB) from `api.skewtape.com/sample/{date}`, and need no key. CI runs them on every push to main and every pull request.

## About

[skewtape](https://skewtape.com) is one API, one MCP server and one schema across the prediction-market venues. This package uses its [Python SDK](https://pypi.org/project/skewtape/) (`skewtape`, installed with it) for the download and the checksums, and keeps the backtest and the LangChain glue. A release is a tag: see [RELEASING.md](RELEASING.md). This example is not endorsed by LangChain.
