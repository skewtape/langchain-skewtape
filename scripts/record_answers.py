"""Record the README's answers from skewtape's live API, dated.

    SKEWTAPE_API_KEY=... python scripts/record_answers.py            # print the block
    SKEWTAPE_API_KEY=... python scripts/record_answers.py --write    # put it in README.md, between its markers
    SKEWTAPE_API_KEY=... python scripts/record_answers.py --quote    # also a quote: reads venue books from here

Made with skewtape (https://skewtape.com). It runs the toolkit once (venues, a market search on Kalshi, one
matched event that resolves alike, its daily candles, 5 seconds of the trades feed and, with --quote only, a quote
of 10 contracts on it, which reads the venues' order books from this machine) and keeps a few fields of each answer,
so the README shows what the tools answer, recorded once and dated: never a live price. A Polymarket row keeps
its ids and numbers, never its text (no Polymarket market text goes in a commit). An error answer is kept as it
came. A Kalshi question that breaks skewtape's copy rules is not shown, and --write refuses a block that breaks
them.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.metadata
import json
import re
import sys
from pathlib import Path
from typing import Any

START = "<!-- recorded answers: start -->"
END = "<!-- recorded answers: end -->"
README = Path(__file__).resolve().parents[1] / "README.md"

# skewtape's copy rules: words the README never shows, their inflections included, and the dashes.
BANNED = re.compile(
    r"\b(?:odds?|bets?|betting|bettors?|picks?|picked|picking|signals?|edges?|tips?|win|wins|won|winning"
    r"|winners?|arbitrage|euros?|llms?|ai-powered|pairs?|paired|cherry-pick(?:s|ed|ing)?)\b"
    "|[\u2014\u2013\u00b7]",
    re.IGNORECASE,
)


def copy_problems(text: str) -> list[str]:
    """The words and dashes in text that skewtape's copy rules ban, each once."""
    return sorted({m.group(0).lower() for m in BANNED.finditer(text)})


def check(block: str) -> None:
    """Refuse a block that breaks the copy rules: the README is skewtape's own copy."""
    problems = copy_problems(block)
    if problems:
        raise SystemExit(
            f"the block holds what skewtape's copy rules ban ({', '.join(problems)}); nothing written"
        )


# What a row of any venue but Kalshi keeps: ids, the status and numbers, never text. A whitelist, so a text
# field the API adds later cannot slip in.
NON_TEXT_FIELDS = (
    "venue",
    "market_id",
    "event_id",
    "token_id",
    "status",
    "res",
    "ts",
    "open",
    "high",
    "low",
    "close",
    "volume",
)


def _kept(row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    kept = {f: row[f] for f in fields if f in row}
    if row.get("venue") not in (None, "kalshi"):
        # Only Kalshi's own text is shown; any other venue's row keeps its ids and numbers.
        kept = {f: v for f, v in kept.items() if f in NON_TEXT_FIELDS}
    return kept


def _list(answer: str, fields: tuple[str, ...], rows: int) -> Any:
    if answer.startswith("error"):
        return answer
    out = json.loads(answer)
    return {
        "count": out["count"],
        "more": out.get("more"),
        "items": [_kept(r, fields) for r in out["items"][:rows]],
    }


def record(
    tools: dict[str, Any], now: dt.datetime, with_quote: bool = False
) -> tuple[str, list[tuple[str, dict[str, Any], Any]]]:
    """Run the calls; return the README block and each (tool, input, answer kept). with_quote adds the quote,
    which reads the venues' order books from this machine, so it is asked for by name."""
    calls: list[tuple[str, dict[str, Any], Any]] = []

    def run(name: str, args: dict[str, Any]) -> str:
        return tools[name].invoke(args)

    venues = run("skewtape_venues", {})
    calls.append(
        (
            "skewtape_venues",
            {},
            venues
            if venues.startswith("error")
            else {
                "count": json.loads(venues)["count"],
                "venues": [v["key"] for v in json.loads(venues)["items"]],
            },
        )
    )
    # Ten markets are read, and the first two whose question passes the copy rules are shown; when none
    # does, two are shown by their ids alone.
    args = {"venue": "kalshi", "status": ["open"], "limit": 10}
    markets = run("skewtape_search_markets", args)
    if not markets.startswith("error"):
        found = json.loads(markets)
        rows = found["items"]
        clean = [r for r in rows if not copy_problems(str(r.get("question", "")))]
        shown = clean[:2] or [{k: v for k, v in r.items() if k != "question"} for r in rows[:2]]
        markets = json.dumps({**found, "items": shown})
    calls.append(
        (
            "skewtape_search_markets",
            args,
            _list(markets, ("venue", "market_id", "question", "status", "close_at"), 2),
        )
    )
    args = {"resolution_equal": True, "limit": 1}
    events = run("skewtape_matched_events", args)
    calls.append(
        (
            "skewtape_matched_events",
            args,
            _list(events, ("event_id", "resolution_equal", "confidence", "status"), 1),
        )
    )
    event_id = None
    if not events.startswith("error") and json.loads(events)["items"]:
        first = json.loads(events)["items"][0]
        event_id = first["event_id"]
        calls[-1][2]["items"][0]["members"] = [
            _kept(m, ("venue", "market_id", "status")) for m in first.get("members", [])
        ]
    if event_id:
        since = (now - dt.timedelta(days=3)).replace(microsecond=0).isoformat()
        args = {"res": "1d", "since": since, "event_id": event_id, "limit": 2}
        candle_fields = ("venue", "market_id", "token_id", "res", "ts", "open", "close", "volume")
        calls.append(("skewtape_candles", args, _list(run("skewtape_candles", args), candle_fields, 2)))
        if with_quote:
            args = {"event_id": event_id, "outcome": "yes", "side": "buy", "size": 10}
            quote = run("skewtape_quote", args)
            if not quote.startswith("error"):
                q = json.loads(quote)
                quote = {
                    "plan": q["plan"],
                    "size_micro": q["size_micro"],
                    "avg_price_micros": q["avg_price_micros"],
                    "net_avg_price_micros": q["net_avg_price_micros"],
                    "legs": [
                        {"venue": leg["venue"], "avg_price_micros": leg["avg_price_micros"]}
                        for leg in q["legs"]
                    ],
                    "skipped": [{"venue": s["venue"], "reason": s["reason"]} for s in q["skipped"]],
                    "warnings": q["warnings"],
                }
            calls.append(("skewtape_quote", args, quote))
    args = {"topics": ["trades"], "seconds": 5, "max_messages": 3}
    feed = run("skewtape_watch_feed", args)
    if not feed.startswith("error"):
        f = json.loads(feed)
        feed = {"count": f["count"], "stopped": f["stopped"], "kinds": [m.get("kind") for m in f["messages"]]}
    calls.append(("skewtape_watch_feed", args, feed))

    try:
        version = importlib.metadata.version("langchain-skewtape")
        sdk = importlib.metadata.version("skewtape")
    except importlib.metadata.PackageNotFoundError:
        version = sdk = "unknown"
    lines = [
        START,
        (
            f"Recorded on {now:%d %b %Y} at {now:%H:%M} UTC with langchain-skewtape {version} and skewtape {sdk}, "
            "on skewtape's live API (fields cut to fit; a Polymarket row keeps its ids and numbers, never its text). "
            "Static: a new run "
            "gives new answers."
        ),
        "",
    ]
    for name, args, answer in calls:
        lines += [
            f"`{name}` with `{json.dumps(args)}`:",
            "",
            "```json",
            json.dumps(answer, indent=1),
            "```",
            "",
        ]
    lines.append(END)
    return "\n".join(lines), calls


def write(readme: str, block: str) -> str:
    """The README with the block between its markers."""
    if readme.count(START) != 1 or readme.count(END) != 1:
        raise SystemExit(f"README.md must hold {START} and {END} once each")
    head, rest = readme.split(START, 1)
    _, tail = rest.split(END, 1)
    return head + block + tail


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="put the block in README.md")
    parser.add_argument(
        "--quote", action="store_true", help="also quote 10 contracts (reads venue order books from here)"
    )
    opts = parser.parse_args(argv)
    from langchain_skewtape import SkewtapeToolkit

    tools = {t.name: t for t in SkewtapeToolkit().get_tools()}
    block, calls = record(tools, dt.datetime.now(dt.UTC), with_quote=opts.quote)
    errors = [name for name, _, answer in calls if isinstance(answer, str)]
    if errors:
        print(f"note: these answered an error, kept as it came: {', '.join(errors)}", file=sys.stderr)
    problems = copy_problems(block)
    if problems:
        print(f"note: the block holds what the copy rules ban: {', '.join(problems)}", file=sys.stderr)
    if opts.write:
        check(block)
        README.write_text(write(README.read_text(), block))
        print(f"wrote {len(calls)} recorded answers into {README}")
    else:
        print(block)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
