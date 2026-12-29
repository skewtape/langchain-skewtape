"""Backtest across venues on a skewtape sample.

Made with skewtape (https://skewtape.com): prediction-market data for builders.

For every matched event, a Yes on one venue and a No on another venue pay one
dollar together, when the two members resolve alike. This module reads the
hourly closes of a sample, prices each member's Yes and No, and measures how far
the cheapest combination strays from one dollar, before and after each venue's
taker fee. It is the computation of notebook 01 in the skewtape sample, as a
function.

Static and dated: it reads the files of one sample folder and makes no network
call. The data keeps the licence the sample ships with.
"""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

# In an hour with no fill, a token keeps its last close for up to CARRY_HOURS hours: a carried price,
# an earlier trade's price and not a trade in that hour, counted apart. 0 counts traded hours only.
DEFAULT_CARRY_HOURS = 6

# Kalshi quotes Yes and No from one book: its No is one dollar less its Yes.
ONE_BOOK_VENUES = {"kalshi"}

LINK_COLUMNS = [
    "event_id",
    "venues",
    "hours",
    "carried_hours",
    "median_gap",
    "median_gap_after_fees",
    "fee_unknown",
]


@dataclass(frozen=True)
class BacktestResult:
    """What a backtest read and measured. Gaps are dollars per Yes and No contract."""

    date: str
    period_from: str
    period_to: str
    events: int
    resolving_alike: int
    links: int
    link_hours: int
    carried_link_hours: int
    links_every_fee_known: int
    links_fee_unknown: int
    median_gap: float | None
    median_gap_after_fees: float | None
    by_link: pd.DataFrame


def load_sample(folder: str | Path) -> dict:
    """Read the files of an unzipped sample folder."""
    folder = Path(folder)
    candles = pd.read_parquet(folder / "candles.parquet")
    return {
        "manifest": json.loads((folder / "manifest.json").read_text()),
        "events": pd.read_parquet(folder / "matched_events.parquet"),
        "markets": pd.read_parquet(folder / "markets.parquet"),
        "fees": pd.read_parquet(folder / "fees.parquet"),
        "candles": candles[candles["res"] == "1h"],
    }


def _outcome_names(outcomes) -> dict:
    """Each outcome's name in an outcome map, to its token id."""
    labels = [o["label"] for o in outcomes]
    repeated = len(set(labels)) != len(labels)
    return {(o["token_id"] if repeated else o["label"]): o["token_id"] for o in outcomes}


def _event_side(event_members, side: str) -> str | None:
    """The event's outcome for side ("yes" or "no"), folded to lower case, or None when the
    members' maps name none, or more than one."""
    entries = [
        (str(e["key"]).casefold(), str(e["value"]).casefold())
        for m in event_members
        for e in m["outcome_map"]
    ]
    named = {v for _, v in entries if v == side} or {v for k, v in entries if k == side}
    return named.pop() if len(named) == 1 else None


def _members(events: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
    """Each active member with a market and a Yes: its Yes and No token and its fee category."""
    market_of = {(m.venue, m.market_id): m for m in markets.itertuples(index=False)}
    rows = []
    for ev in events.itertuples(index=False):
        yes, no = _event_side(ev.members, "yes"), _event_side(ev.members, "no")
        for m in ev.members:
            market = market_of.get((m["venue"], m["market_id"]))
            if m["status"] != "active" or market is None:
                continue
            names = _outcome_names(market.outcomes)
            token_of = {str(e["value"]).casefold(): names.get(e["key"]) for e in m["outcome_map"]}
            if yes is None or token_of.get(yes) is None:
                continue
            rows.append(
                {
                    "event_id": ev.event_id,
                    "venue": m["venue"],
                    "market_id": m["market_id"],
                    "yes_token": token_of[yes],
                    "no_token": None if no is None else token_of.get(no),
                    "fee_category": market.fee_category,
                }
            )
    return pd.DataFrame(
        rows, columns=["event_id", "venue", "market_id", "yes_token", "no_token", "fee_category"]
    )


def _hourly(
    candles: pd.DataFrame, markets: pd.DataFrame, period: pd.DatetimeIndex, carry_hours: int
) -> pd.DataFrame:
    """Each token's price every hour of the period: the hour's close where it traded, else its last close
    of up to carry_hours hours before (carried, traded False), never past its market's scheduled close."""
    close_at = {(m.venue, m.market_id): m.close_at for m in markets.itertuples(index=False)}

    def token_hours(token):
        venue, market_id, _ = token.name
        close = token.drop_duplicates("ts", keep="last").set_index("ts")["close"].reindex(period)
        out = pd.DataFrame(
            {
                "ts": period,
                "close": close.ffill(limit=carry_hours) if carry_hours else close,
                "traded": close.notna().to_numpy(),
            }
        )
        out = out[out["close"].notna()]
        end = close_at.get((venue, market_id))
        if end is not None and not pd.isna(end):
            out = out[out["traded"] | (out["ts"] < end)]
        return out

    columns = ["venue", "market_id", "token_id", "ts", "close", "traded"]
    if not len(candles):
        return pd.DataFrame(columns=columns)
    return (
        candles.groupby(["venue", "market_id", "token_id"])[["ts", "close"]]
        .apply(token_hours)
        .reset_index(level=[0, 1, 2])
        .reset_index(drop=True)[columns]
    )


def _taker_fee(formula: str, params: dict, p):
    """The taker fee of one contract at prices p, before the venue rounds an order's fee."""
    if formula == "quadratic":
        return params["rate_micros"] / 1e6 * p * (1 - p)
    if formula == "complement":
        return params["rate_micros"] / 1e6 * (1 - p)
    if formula == "flat_bps":
        return params["bps"] / 1e4 * p
    if formula == "min_price":
        return params["rate_micros"] / 1e6 * np.minimum(p, 1 - p)
    if formula == "notional_quadratic":
        return params["rate_micros"] / 1e6 * p * p * (1 - p)
    if formula == "cent_bucket_bps":
        cents = np.floor(p * 100 + 0.5)  # the price in whole cents, a half cent up
        return np.floor(params["peak_bps"] * np.maximum(np.minimum(cents, 100 - cents), 0) / 50) / 1e4 * p
    if formula == "zero":
        return 0 * p
    return np.nan * p  # a formula this module does not know: unknown


def _charges(row) -> tuple:
    """What a fee row charges by: everything but its name, period and source."""
    params = [
        tuple(sorted((p["key"], p["value"]) for p in row[c])) for c in ("taker_params", "maker_rebate_params")
    ]
    return (
        row["formula"],
        row["rounding"],
        None if pd.isna(row["min_fee_micros"]) else row["min_fee_micros"],
        *params,
    )


def _with_joined_fee_rows(fees: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
    """A Polymarket fee_category can join the names of rows that charge alike ("finance|mentions"): a row
    under the joined name, while every row it names is in force and charges the same."""
    joined = []
    categories = prices.loc[prices["venue"] == "polymarket", "fee_category"]
    for key in sorted({c for c in categories if isinstance(c, str) and "|" in c}):
        named = [
            fees[(fees["venue"] == "polymarket") & (fees["category"] == name)].to_dict("records")
            for name in key.split("|")
        ]
        for rows in itertools.product(*named):
            start = max(r["effective_from"] for r in rows)
            ends = [r["effective_to"] for r in rows if not pd.isna(r["effective_to"])]
            if len({_charges(r) for r in rows}) == 1 and all(start < end for end in ends):
                joined.append(
                    {
                        **rows[0],
                        "category": key,
                        "effective_from": start,
                        "effective_to": min(ends, default=pd.NaT),
                    }
                )
    if not joined:
        return fees
    columns = {c: pd.Series([row[c] for row in joined], dtype=fees[c].dtype) for c in fees.columns}
    return pd.concat([fees, pd.DataFrame(columns)], ignore_index=True)


def _add_fees(prices: pd.DataFrame, fees: pd.DataFrame, manifest: dict) -> pd.DataFrame:
    """The taker fee of one Yes and of one No contract in each member hour: the market's category's row first,
    then the venue's "*" row for the rest (never for joined names, nor for a venue whose fee category the
    sample withholds). An hour with no row has its fee unknown, never zero."""
    fees = _with_joined_fee_rows(fees, prices)
    is_joined = (prices["venue"] == "polymarket") & prices["fee_category"].map(
        lambda c: isinstance(c, str) and "|" in c
    ).astype(bool)
    withheld = {v["venue"] for v in manifest["venues"] if "fee_category" in (v.get("mask_fields") or [])}
    prices["fee_yes"] = np.nan
    prices["fee_no"] = np.nan
    priced = pd.Series(False, index=prices.index)
    for star in (False, True):
        for row in fees.itertuples(index=False):
            if (row.category == "*") != star:
                continue
            params = {entry["key"]: entry["value"] for entry in row.taker_params}
            live = (prices["venue"] == row.venue) & (prices["ts"] >= row.effective_from)
            if not pd.isna(row.effective_to):
                live &= prices["ts"] < row.effective_to
            if star:
                live &= ~priced & ~prices["venue"].isin(withheld) & ~is_joined
            else:
                live &= prices["fee_category"] == row.category
            prices.loc[live, "fee_yes"] = _taker_fee(row.formula, params, prices.loc[live, "yes"])
            prices.loc[live, "fee_no"] = _taker_fee(row.formula, params, prices.loc[live, "no"])
            priced |= live
    return prices


def _prices(members: pd.DataFrame, hourly: pd.DataFrame) -> pd.DataFrame:
    """Each member's Yes and No close in each hour both exist (Kalshi's No is one dollar less its Yes)."""
    keys = ["event_id", "venue", "market_id", "ts"]
    yes = members.merge(
        hourly, left_on=["venue", "market_id", "yes_token"], right_on=["venue", "market_id", "token_id"]
    )
    no = members.merge(
        hourly, left_on=["venue", "market_id", "no_token"], right_on=["venue", "market_id", "token_id"]
    )
    prices = (
        yes[keys + ["close", "traded"]]
        .rename(columns={"close": "yes", "traded": "yes_traded"})
        .merge(
            no[keys + ["close", "traded"]].rename(columns={"close": "no", "traded": "no_traded"}),
            on=keys,
            how="left",
        )
    )
    one_book = prices["venue"].isin(ONE_BOOK_VENUES)
    prices.loc[one_book, "no"] = 1 - prices.loc[one_book, "yes"]
    prices.loc[one_book, "no_traded"] = prices.loc[one_book, "yes_traded"]
    prices = prices.dropna(subset=["no"])
    # A member's hour is traded when every price it reads traded in that hour.
    prices["traded"] = prices["yes_traded"].astype(bool) & prices["no_traded"].astype(bool)
    return prices.drop(columns=["yes_traded", "no_traded"]).merge(
        members[["event_id", "venue", "market_id", "fee_category"]], on=["event_id", "venue", "market_id"]
    )


def _links(prices: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """Every two members of one event on different venues, hour by hour, with the gap from one dollar."""
    links = prices.merge(prices, on=["event_id", "ts"], suffixes=("_i", "_j"))
    # One link for each two members: the one whose (venue, market_id) sorts first is i. The two are compared
    # one at a time, never joined into one string, which two different members can share.
    first = (links["venue_i"] < links["venue_j"]) | (
        (links["venue_i"] == links["venue_j"]) & (links["market_id_i"] < links["market_id_j"])
    )
    links = links[(links["venue_i"] != links["venue_j"]) & first].copy()
    s_ij = links["yes_i"] + links["no_j"]
    s_ji = links["yes_j"] + links["no_i"]
    links["gap"] = 1 - np.minimum(s_ij, s_ji)
    # After fees: each combination with its own two fees; an unknown fee leaves it empty.
    links["gap_after_fees"] = 1 - np.minimum(
        s_ij + links["fee_yes_i"] + links["fee_no_j"], s_ji + links["fee_yes_j"] + links["fee_no_i"]
    )
    # An event whose resolution_equal is null does not resolve alike: only a True counts.
    links["resolution_equal"] = (
        links["event_id"].map(events.set_index("event_id")["resolution_equal"]).eq(True)
    )
    # A link hour is traded when both members traded in it; otherwise a price on one side or both is carried.
    links["traded"] = links["traded_i"].astype(bool) & links["traded_j"].astype(bool)
    return links


def _summarise(group: pd.DataFrame) -> pd.Series:
    group = group.sort_values("ts")
    after = group["gap_after_fees"]
    fee_unknown = sorted(
        {
            v
            for v, f in (
                (group["venue_i"].iloc[0], group["fee_yes_i"]),
                (group["venue_j"].iloc[0], group["fee_yes_j"]),
            )
            if f.isna().any()
        }
    )
    return pd.Series(
        {
            "venues": f"{group['venue_i'].iloc[0]} / {group['venue_j'].iloc[0]}",
            "hours": len(group),
            "carried_hours": int((~group["traded"]).sum()),
            "median_gap": group["gap"].median(),
            "median_gap_after_fees": after.median() if after.notna().all() else np.nan,
            "fee_unknown": ", ".join(fee_unknown),
        }
    )


def run_backtest(sample: dict, carry_hours: int = DEFAULT_CARRY_HOURS) -> BacktestResult:
    """Measure the parity gap of every link of a loaded sample (load_sample)."""
    manifest, events, markets = sample["manifest"], sample["events"], sample["markets"]
    period = pd.date_range(manifest["period"]["from"], manifest["period"]["to"], freq="h", inclusive="left")
    members = _members(events, markets)
    hourly = _hourly(sample["candles"], markets, period, carry_hours)
    prices = _add_fees(_prices(members, hourly), sample["fees"], manifest)
    links = _links(prices, events)
    link_keys = ["event_id", "market_id_i", "market_id_j", "resolution_equal"]
    if len(links):
        by_link = links.groupby(link_keys).apply(_summarise, include_groups=False).reset_index()
    else:
        by_link = pd.DataFrame(columns=link_keys + LINK_COLUMNS[1:])
    same = by_link[by_link["resolution_equal"].eq(True)]
    known = same[same["fee_unknown"] == ""]
    return BacktestResult(
        date=manifest["date"],
        period_from=manifest["period"]["from"][:10],
        period_to=manifest["period"]["to"][:10],
        events=len(events),
        resolving_alike=int(events["resolution_equal"].eq(True).sum()),
        links=len(same),
        link_hours=int(same["hours"].sum()),
        carried_link_hours=int(same["carried_hours"].sum()),
        links_every_fee_known=len(known),
        links_fee_unknown=len(same) - len(known),
        median_gap=float(known["median_gap"].median()) if len(known) else None,
        median_gap_after_fees=float(known["median_gap_after_fees"].median()) if len(known) else None,
        by_link=same[[c for c in LINK_COLUMNS if c in same.columns]].reset_index(drop=True),
    )


def _count_links(n: int) -> str:
    return f"{n} link" if n == 1 else f"{n} links"


def format_report(result: BacktestResult) -> str:
    """The result as the lines the tool and the example print."""
    lines = [
        f"skewtape sample {result.date} (static, dated): {result.period_from} to {result.period_to}",
        f"matched events read: {result.events}; resolving alike: {result.resolving_alike}",
        (
            f"links resolving alike with common hours: {result.links}; hours: {result.link_hours} "
            f"({result.carried_link_hours} with a carried price)"
        ),
    ]
    if result.median_gap is None:
        lines.append("no link has every fee known in this sample")
    else:
        lines.append(
            f"across {_count_links(result.links_every_fee_known)} with every fee known: median gap {result.median_gap:.4f} "
            f"before fees, {result.median_gap_after_fees:.4f} after "
            f"({_count_links(result.links_fee_unknown)} with a fee unknown, left out)"
        )
    return "\n".join(lines)
