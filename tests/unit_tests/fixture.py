"""A small synthetic sample for the unit tests: three events over one day, no network.

Made with skewtape (https://skewtape.com). The numbers are made up, shaped like a sample's files.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

START = datetime(2026, 1, 1, tzinfo=UTC)
END = datetime(2026, 1, 2, tzinfo=UTC)
TS = pa.timestamp("ms", tz="UTC")

KV = pa.list_(
    pa.struct([pa.field("key", pa.string(), nullable=False), pa.field("value", pa.int64(), nullable=False)])
)
MAP = pa.list_(
    pa.struct([pa.field("key", pa.string(), nullable=False), pa.field("value", pa.string(), nullable=False)])
)
MEMBER = pa.struct(
    [
        pa.field("venue", pa.string(), nullable=False),
        pa.field("market_id", pa.string(), nullable=False),
        pa.field("outcome_map", MAP, nullable=False),
        pa.field("status", pa.string(), nullable=False),
    ]
)
OUTCOMES = pa.list_(
    pa.struct(
        [pa.field("label", pa.string(), nullable=False), pa.field("token_id", pa.string(), nullable=False)]
    )
)

# A member's outcome map: its market's own label (the key) to the event's outcome (the value).
YES_NO = [{"key": "Yes", "value": "yes"}, {"key": "No", "value": "no"}]


def _member(venue: str, market_id: str) -> dict:
    return {"venue": venue, "market_id": market_id, "outcome_map": YES_NO, "status": "active"}


def _hours(first: int, last: int) -> list[datetime]:
    return [datetime(2026, 1, 1, h, tzinfo=UTC) for h in range(first, last + 1)]


def build_sample(
    folder: Path,
    close_at: datetime | None = None,
    fee_from: datetime | None = None,
    star_fee: bool = False,
    withhold: str | None = None,
    null_event: bool = False,
) -> Path:
    """Write the sample's files into folder and return it.

    Event E1 (resolves alike): Kalshi K1 (Yes 0.40, its No one dollar less) against Polymarket P1 (Yes 0.45,
    No 0.55), traded in hours 0 to 2, then carried for 6 hours. Event E2 is the same prices but does not
    resolve alike. Event E3 resolves alike, but its Polymarket market's fee category has no fee row. With
    close_at, every market closes then, and carries no price past it. With fee_from, the Polymarket fee
    row starts then, so the hours before it have no fee. With star_fee, Polymarket also has a "*" fee row
    (3%), for the markets whose category has no row of their own. With withhold (a venue), the manifest
    masks that venue's fee_category, so its markets carry none. With null_event, a fourth event E4 has the
    same prices as E1 and a null resolution_equal.
    """
    folder.mkdir(parents=True, exist_ok=True)
    events = [
        ("E1", True, "K1", "P1"),
        ("E2", False, "K2", "P2"),
        ("E3", True, "K3", "P3"),
    ]
    if null_event:
        events.append(("E4", None, "K4", "P4"))
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "event_id": e,
                    "question_canonical": f"Question {e}",
                    "resolution_equal": alike,
                    "rule_note": "",
                    "members": [_member("kalshi", k), _member("polymarket", p)],
                }
                for e, alike, k, p in events
            ],
            schema=pa.schema(
                [
                    pa.field("event_id", pa.string()),
                    pa.field("question_canonical", pa.string()),
                    pa.field("resolution_equal", pa.bool_()),
                    pa.field("rule_note", pa.string()),
                    pa.field("members", pa.list_(MEMBER)),
                ]
            ),
        ),
        folder / "matched_events.parquet",
    )
    categories = {
        "K1": "quadratic:1",
        "K2": "quadratic:1",
        "K3": "quadratic:1",
        "P1": "sports",
        "P2": "sports",
        "P3": "unlisted",
        "K4": "quadratic:1",
        "P4": "sports",
    }
    market_rows = []
    for ids in ((k, p) for _, _, k, p in events):
        for market_id in ids:
            venue = "kalshi" if market_id.startswith("K") else "polymarket"
            market_rows.append(
                {
                    "venue": venue,
                    "market_id": market_id,
                    "outcomes": [
                        {"label": "Yes", "token_id": f"{market_id}-y"},
                        {"label": "No", "token_id": f"{market_id}-n"},
                    ],
                    "close_at": close_at,
                    "fee_category": None if venue == withhold else categories[market_id],
                }
            )
    pq.write_table(
        pa.Table.from_pylist(
            market_rows,
            schema=pa.schema(
                [
                    pa.field("venue", pa.string()),
                    pa.field("market_id", pa.string()),
                    pa.field("outcomes", OUTCOMES),
                    pa.field("close_at", TS),
                    pa.field("fee_category", pa.string()),
                ]
            ),
        ),
        folder / "markets.parquet",
    )
    quadratic = lambda micros: [
        {"key": "rate_micros", "value": micros},
        {"key": "round_step_micros", "value": 10},
    ]
    fee_rows = [
        {
            "venue": "kalshi",
            "category": "quadratic:1",
            "effective_from": START,
            "effective_to": None,
            "formula": "quadratic",
            "taker_params": quadratic(70_000),
            "maker_rebate_params": [],
            "min_fee_micros": None,
            "rounding": "up",
        },
        {
            "venue": "polymarket",
            "category": "sports",
            "effective_from": fee_from or START,
            "effective_to": None,
            "formula": "quadratic",
            "taker_params": quadratic(50_000),
            "maker_rebate_params": [],
            "min_fee_micros": None,
            "rounding": "down",
        },
    ]
    if star_fee:
        fee_rows.append(
            {**fee_rows[1], "category": "*", "effective_from": START, "taker_params": quadratic(30_000)}
        )
    pq.write_table(
        pa.Table.from_pylist(
            fee_rows,
            schema=pa.schema(
                [
                    pa.field("venue", pa.string()),
                    pa.field("category", pa.string()),
                    pa.field("effective_from", TS),
                    pa.field("effective_to", TS),
                    pa.field("formula", pa.string()),
                    pa.field("taker_params", KV),
                    pa.field("maker_rebate_params", KV),
                    pa.field("min_fee_micros", pa.int64()),
                    pa.field("rounding", pa.string()),
                ]
            ),
        ),
        folder / "fees.parquet",
    )
    candle_rows = []
    for _, _, k, p in events:
        for hour in _hours(0, 2):
            candle_rows.append(
                {
                    "venue": "kalshi",
                    "market_id": k,
                    "token_id": f"{k}-y",
                    "res": "1h",
                    "ts": hour,
                    "close": 0.40,
                }
            )
            candle_rows.append(
                {
                    "venue": "polymarket",
                    "market_id": p,
                    "token_id": f"{p}-y",
                    "res": "1h",
                    "ts": hour,
                    "close": 0.45,
                }
            )
            candle_rows.append(
                {
                    "venue": "polymarket",
                    "market_id": p,
                    "token_id": f"{p}-n",
                    "res": "1h",
                    "ts": hour,
                    "close": 0.55,
                }
            )
    pq.write_table(
        pa.Table.from_pylist(
            candle_rows,
            schema=pa.schema(
                [
                    pa.field("venue", pa.string()),
                    pa.field("market_id", pa.string()),
                    pa.field("token_id", pa.string()),
                    pa.field("res", pa.string()),
                    pa.field("ts", TS),
                    pa.field("close", pa.float64()),
                ]
            ),
        ),
        folder / "candles.parquet",
    )
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "date": "2026-01-02",
                "period": {"from": "2026-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z"},
                "venues": [
                    {
                        "venue": v,
                        "effect": "allow",
                        **({"mask_fields": ["fee_category"]} if v == withhold else {}),
                    }
                    for v in ("kalshi", "polymarket")
                ],
            }
        )
    )
    return folder
