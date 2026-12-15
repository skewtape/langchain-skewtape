"""A LangChain agent that answers one question with skewtape's tools, for a terminal recording.

Made with skewtape (https://skewtape.com): prediction-market data for builders.

    pip install langchain-skewtape langchain langchain-anthropic
    export SKEWTAPE_API_KEY=...      # a Pro key reads the live spread (the event_spread topic)
    export ANTHROPIC_API_KEY=...
    python examples/demo_agent.py "Is the Fed's January 2027 rate hike market priced the same on Kalshi and Polymarket? Give each venue's yes ask and when it resolves."

It prints each tool call (its name and arguments), a short line of what the tool answered, and the agent's answer as
the end, starting "Agent: " (wrapped at word boundaries, with a 7 space indent). Both keys are read from the environment and are never printed. The agent is
LangChain's own (create_agent) on claude-sonnet-5-5 and the toolkit's real tools; the tools place nothing.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import textwrap
from collections.abc import Mapping, Sequence
from typing import Any, TextIO

MODEL = "claude-sonnet-5-5"
WIDTH = 140  # the width of the recording: a line is cut to fit it, the answer is wrapped to it

SYSTEM_PROMPT = """You answer questions about prediction markets with skewtape's tools. Use few steps. Your \
final answer is two sentences of plain text, with no markdown and no lists.

To compare one question across venues:
1. Find the matched event with skewtape_matched_events: set venue to kalshi and limit to 100, and set no other \
filter, so that events whose rules differ are listed too. Each event has a question_canonical and its member \
markets: take the event about the question. If it is not in the list, list again with order desc, or search the \
market with skewtape_search_markets using one short keyword such as Fed (venue kalshi, status open) and look for \
its market id among the members.
2. Read the event's live spread with skewtape_watch_feed: topics ["event_spread"], events [the event id], \
max_messages 1, seconds 8. Each member's quotes hold the best ask for each outcome.
3. Read when the event resolves with skewtape_get_matched_event (resolves_at), and look at its resolution_equal.
Quote each price as the tool gives it, in dollars, with its venue's name. If resolution_equal is false, say in \
your answer that the two markets resolve differently. Never guess a price."""

# writing rules: begin. The one place in this file that names the banned words.
# The words the site's writing rules ban, and the rules themselves, as the agent is told them. The check below
# (findings) is the same list, so what the agent is told and what is checked cannot drift apart.
BANNED_WORDS = (
    "odds",
    "bets",
    "betting",
    "picks",
    "signals",
    "edge",
    "tips",
    "win",
    "wins",
    "won",
    "winning",
    "forecast",
    "forecasts",
    "arbitrage",
    "euro",
    "LLM",
    "AI-powered",
)

RULES_PROMPT = (
    "Writing rules for your answer. Use plain, short sentences. Use no em dashes and no en dashes: use commas "
    'or periods. Write skewtape in lowercase. Never say how many venues there are, and do not write "both '
    'venues": say "each venue". Use no emoji and no markdown. Never use these words: '
    + ", ".join(BANNED_WORDS)
    + "."
)

BANNED = re.compile(
    r"\b(?:odds?|bets?|betting|bettors?|picks?|picked|picking|signals?|edges?|tips?|win|wins|won|winning|winners?"
    r"|forecasts?|forecasted|forecasting|arbitrage|euros?|llms?|ai-powered|opportunit(?:y|ies))\b",
    re.IGNORECASE,
)
DASH = re.compile(r"\s*[\u2014\u2013\u00b7]\s*")  # em dash, en dash and the middot, which the rules ban too
EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b50\ufe0f\u200d]")
BRAND = re.compile(r"\bskewtape\b", re.IGNORECASE)
VENUE_COUNT = re.compile(
    r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|several|many|multiple|both)"
    r"\s+(?:[\w-]+\s+)?venues\b",
    re.IGNORECASE,
)


# writing rules: end


def findings(text: str) -> list[str]:
    """What in text breaks the writing rules: a dash, an emoji, a brand name not in lowercase, a count of
    venues or a banned word. Each is named once. The names are for the agent's rewrite, never printed."""
    found = {"a dash" for _ in DASH.finditer(text)}
    found |= {"an emoji" for _ in EMOJI.finditer(text)}
    found |= {f"{m.group(0)} (write skewtape)" for m in BRAND.finditer(text) if m.group(0) != "skewtape"}
    found |= {m.group(0).lower() for m in VENUE_COUNT.finditer(text)}
    found |= {m.group(0).lower() for m in BANNED.finditer(text)}
    return sorted(found)


def tidy(text: str) -> str:
    """text with what breaks the writing rules taken out: a dash becomes a comma, an emoji goes, the brand is
    lowercase and a count of venues or a banned word becomes ... . What the tools print is cleaned this way, so the
    recording holds none of it."""
    text = DASH.sub(", ", text)
    text = EMOJI.sub("", text)
    text = BRAND.sub("skewtape", text)
    text = VENUE_COUNT.sub("...", text)
    return BANNED.sub("...", text)


KEY_PATTERN = re.compile(r"KEY|TOKEN|SECRET|PASSWORD", re.IGNORECASE)


def secrets_of(env: Mapping[str, str]) -> list[str]:
    """The values in env that are secrets by their names, longest first: they are never printed."""
    values = {v for k, v in env.items() if KEY_PATTERN.search(k) and len(v) >= 6}
    return sorted(values, key=len, reverse=True)


class Printer:
    """Writes lines to a stream, cut to the recording's width, in colour on a terminal, with every secret
    in the environment replaced by ***."""

    def __init__(self, out: TextIO, secrets: Sequence[str] = (), width: int = WIDTH):
        self.out = out
        self.secrets = list(secrets)
        self.width = width
        self.colour = out.isatty() and "NO_COLOR" not in os.environ

    def clean(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text

    def cut(self, text: str, room: int) -> str:
        text = " ".join(text.split())
        return text if len(text) <= room else text[: max(room - 3, 0)] + "..."

    def line(self, text: str, style: str = "") -> None:
        text = tidy(self.clean(text))
        if self.colour and style:
            text = f"\x1b[{style}m{text}\x1b[0m"
        print(text, file=self.out, flush=True)

    def call(self, name: str, args: Mapping[str, Any]) -> None:
        shown = ", ".join(
            f"{k}={json.dumps(v, separators=(',', ':'), ensure_ascii=False)}"
            for k, v in args.items()
            if v is not None
        )
        self.line(self.cut(tidy(f"> {name}({shown})"), self.width - 1), "1;36")

    def result(self, text: str) -> None:
        self.line("  " + self.cut(tidy(brief(self.clean(text))), self.width - 3), "2")

    def answer(self, text: str) -> None:
        words = "Agent: " + " ".join(tidy(text).split())
        for part in textwrap.wrap(words, width=self.width - 1, subsequent_indent=" " * len("Agent: ")):
            self.line(part, "1;32")


def label(item: Any) -> str:
    """A short name for one row of a tool's answer: its venue and market id, or its event id."""
    if not isinstance(item, dict):
        return str(item)
    if item.get("event_id"):
        return str(item["event_id"])
    if item.get("market_id"):
        return f"{item.get('venue', '')} {item['market_id']}".strip()
    return str(item.get("venue") or "row")


def brief(text: str) -> str:
    """What a tool answered, in one line: a list says how many rows and names the first, a feed read says what
    arrived, an error says itself, and anything else is its JSON, to be cut."""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        names = ", ".join(label(i) for i in data["items"][:3])
        more = " (more)" if data.get("more") else ""
        count = len(data["items"])
        rows = f"{count} row" if count == 1 else f"{count} rows"
        return f"{rows}{more}: {names}" if names else rows
    if isinstance(data, dict) and isinstance(data.get("messages"), list):
        kinds = ", ".join(
            sorted(
                {
                    f"{m.get('topic', '')} {m.get('payload', {}).get('event_id', '')}".strip()
                    for m in data["messages"]
                }
            )
        )
        return f"{len(data['messages'])} message(s) from the feed: {kinds}"
    if isinstance(data, dict) and data.get("event_id"):
        return f"{data['event_id']}, resolves {data.get('resolves_at') or 'at a time not given'}"
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def text_of(content: Any) -> str:
    """The text of a message's content, which is a string or a list of blocks."""
    if isinstance(content, str):
        return content
    parts = [b.get("text", "") if isinstance(b, dict) else str(b) for b in content or []]
    return "".join(p for p in parts if p)


def run(agent: Any, question: str, printer: Printer, steps: int) -> str | None:
    """Stream the agent's work: print each tool call and each answer of a tool; return the final text."""
    final = None
    stream = agent.stream(
        {"messages": [{"role": "user", "content": question}]},
        {"recursion_limit": steps},
        stream_mode="updates",
    )
    for update in stream:
        for payload in (update or {}).values():
            for message in (payload or {}).get("messages", []):
                kind = getattr(message, "type", "")
                if kind == "ai" and getattr(message, "tool_calls", None):
                    for call in message.tool_calls:
                        printer.call(call["name"], call["args"])
                elif kind == "ai":
                    final = text_of(message.content) or final
                elif kind == "tool":
                    printer.result(text_of(message.content))
    return final


def polish(answer: str, model: Any, tries: int = 2) -> str:
    """The answer, made to follow the writing rules: if it breaks one, the model rewrites it (at most tries times),
    told what broke. What still breaks the rules after that is taken out when the answer is printed."""
    for _ in range(tries):
        found = findings(answer)
        if not found:
            break
        ask = f"Rewrite this answer so it breaks none of the rules. Keep every fact and number. Problems: {', '.join(found)}.\n\n{answer}"
        reply = model.invoke([("system", RULES_PROMPT), ("user", ask)])
        answer = text_of(reply.content) or answer
    return answer


def build_agent(model: Any, toolkit: Any, hint: str = "") -> Any:
    from langchain.agents import create_agent

    prompt = SYSTEM_PROMPT + "\n\n" + RULES_PROMPT + (f"\n{hint}" if hint else "")
    return create_agent(model=model, tools=toolkit.get_tools(), system_prompt=prompt)


def main(
    argv: Sequence[str] | None = None,
    *,
    model: Any = None,
    toolkit: Any = None,
    out: TextIO | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """model, toolkit, out and env are for tests; a run builds ChatAnthropic and the toolkit from the environment."""
    env = os.environ if env is None else env
    out = out or sys.stdout
    parser = argparse.ArgumentParser(description="One question to a LangChain agent with skewtape's tools.")
    parser.add_argument("question", nargs="+", help="the question, quoted or not")
    parser.add_argument("--hint", default="", help="one more line for the agent's instructions")
    parser.add_argument(
        "--steps", type=int, default=14, help="the most steps the agent may take (default 14)"
    )
    args = parser.parse_args(argv)
    printer = Printer(out, secrets_of(env))
    if model is None:
        missing = [name for name in ("SKEWTAPE_API_KEY", "ANTHROPIC_API_KEY") if not env.get(name)]
        if missing:
            print(f"set {' and '.join(missing)} in the environment", file=sys.stderr)
            return 2
        from langchain_anthropic import ChatAnthropic

        model = ChatAnthropic(model=MODEL, max_tokens=1024)
    if toolkit is None:
        from langchain_skewtape import SkewtapeToolkit

        toolkit = SkewtapeToolkit()
    try:
        final = run(build_agent(model, toolkit, args.hint), " ".join(args.question), printer, args.steps)
    except Exception as exc:  # noqa: BLE001  the run ends with the error's type and text, never a stack trace or a key
        printer.line(f"error: {type(exc).__name__}: {exc}")
        return 1
    if not final:
        printer.line("error: the agent gave no answer")
        return 1
    with contextlib.suppress(Exception):  # a failed rewrite leaves the answer as it was; printing cleans it
        final = polish(final, model)
    printer.answer(final)
    return 0


if __name__ == "__main__":
    sys.exit(main())
