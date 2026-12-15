"""Made with skewtape (https://skewtape.com). The demo agent, on a fake skewtape API and a fake model: no keys."""

import importlib.util
import io
import json
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("langchain")  # create_agent: the example needs it, the package does not

from fake_api import HELLO, SUBSCRIBED, FakeApi, FakeFeedClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from langchain_skewtape import SkewtapeToolkit

ROOT = Path(__file__).parents[2]


def load(relative: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


demo = load("examples/demo_agent.py", "demo_agent")

QUESTION = "Is the rain market priced the same on both venues? Give each yes ask and when it resolves."
KEYS = {"SKEWTAPE_API_KEY": "sk-test-0123456789abcdef", "ANTHROPIC_API_KEY": "sk-ant-test-fedcba9876543210"}
EVENT = "st_evt_00412"


def call(name: str, args: dict, n: int) -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": f"call-{n}", "type": "tool_call"}]
    )


def spread_frame() -> dict:
    def quote(ask: str) -> dict:
        return {
            "outcome": "Yes",
            "token_id": "t",
            "status": "ok",
            "derived": False,
            "ask": ask,
            "bid": "0.40",
        }

    payload = {
        "event_id": EVENT,
        "at": "2026-12-15T13:00:00Z",
        "members": [
            {"venue": "kalshi", "market_id": "KXTEST-RAIN-26NOV03", "quotes": [quote("0.43")]},
            {"venue": "polymarket", "market_id": "0x8b2e", "quotes": [quote("0.45")]},
        ],
        "spreads": [],
    }
    return {"op": "event", "topic": "event_spread", "kind": "spread", "seq": 101, "payload": payload}


class ScriptedModel(GenericFakeChatModel):
    """A model that says what the script says, and takes the tools it is bound to without using them."""

    def bind_tools(self, tools, **kwargs):
        return self


def scripted(*messages: AIMessage) -> ScriptedModel:
    return ScriptedModel(messages=iter(messages))


def the_script(answer: str = "Kalshi's yes ask is 0.43 and Polymarket's is 0.45; it resolves 3 Nov 2026."):
    return scripted(
        call("skewtape_search_markets", {"venue": "kalshi", "q": "rain", "status": ["open"]}, 1),
        call("skewtape_matched_events", {"venue": "kalshi", "limit": 100}, 2),
        call(
            "skewtape_watch_feed",
            {"topics": ["event_spread"], "events": [EVENT], "max_messages": 1, "seconds": 8},
            3,
        ),
        call("skewtape_get_matched_event", {"event_id": EVENT}, 4),
        AIMessage(content=[{"type": "text", "text": answer}]),
    )


def fake_toolkit(api: FakeApi | None = None) -> SkewtapeToolkit:
    client = (api or FakeApi()).client()
    client.stream = FakeFeedClient([HELLO, SUBSCRIBED, spread_frame()]).stream
    return SkewtapeToolkit(client=client)


def run(model=None, toolkit=None, argv=(QUESTION,), env=None):
    out = io.StringIO()
    status = demo.main(
        list(argv), model=model or the_script(), toolkit=toolkit or fake_toolkit(), out=out, env=env or KEYS
    )
    return status, out.getvalue().splitlines()


def test_it_prints_each_tool_call_a_short_result_and_the_answer_last():
    status, lines = run()
    assert status == 0
    assert lines[1] == (
        "  2 rows: kalshi KXTEST-RAIN-26NOV03, "
        "polymarket 0x8b2e5f0c4d7a19e3b6f2c8a0d4e7b1f39c5a2d8e6b0f4c7a1d9e3b5f8c2a6d40"
    ), "at 140 wide the whole line fits"
    assert lines == [
        '> skewtape_search_markets(venue="kalshi", q="rain", status=["open"])',
        lines[1],
        '> skewtape_matched_events(venue="kalshi", limit=100)',
        f"  1 row: {EVENT}",
        f'> skewtape_watch_feed(topics=["event_spread"], events=["{EVENT}"], max_messages=1, seconds=8)',
        f"  1 message(s) from the feed: event_spread {EVENT}",
        f'> skewtape_get_matched_event(event_id="{EVENT}")',
        f"  {EVENT}, resolves 2026-11-03T10:00:16+00:00",
        "Agent: Kalshi's yes ask is 0.43 and Polymarket's is 0.45; it resolves 3 Nov 2026.",
    ]


def test_no_line_is_wider_than_the_recording():
    _, lines = run()
    assert max(len(line) for line in lines) <= demo.WIDTH


def test_a_short_answer_is_one_line_starting_agent_even_if_the_model_wraps_it():
    _, lines = run(model=scripted(AIMessage(content="Two lines,\n\n  with   spaces.")))
    assert lines == ["Agent: Two lines, with spaces."]


def test_the_keys_are_never_printed_even_if_the_model_repeats_one():
    model = scripted(
        call("skewtape_get_matched_event", {"event_id": KEYS["SKEWTAPE_API_KEY"]}, 1),
        AIMessage(content=f"My key is {KEYS['ANTHROPIC_API_KEY']}."),
    )
    _, lines = run(model=model)
    text = "\n".join(lines)
    assert not any(v in text for v in KEYS.values())
    assert "***" in text


def test_a_tool_that_fails_shows_its_error_and_the_run_goes_on():
    toolkit = fake_toolkit(FakeApi("forbidden_plan"))
    model = scripted(call("skewtape_get_matched_event", {"event_id": EVENT}, 1), AIMessage(content="No."))
    status, lines = run(model=model, toolkit=toolkit)
    assert status == 0
    assert lines[1].startswith("  error plan_required: this needs the builder plan")
    assert lines[-1] == "Agent: No."


def test_a_run_that_fails_ends_with_the_error_and_exit_1():
    class Broken(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, *args, **kwargs):
            raise RuntimeError("the model is down")

    status, lines = run(model=Broken(messages=iter([])))
    assert (status, lines) == (1, ["error: RuntimeError: the model is down"])


def test_a_tool_line_wider_than_the_recording_is_cut_with_three_dots():
    out = io.StringIO()
    printer = demo.Printer(out, width=60)
    printer.call("skewtape_search_markets", {"q": "x" * 200})
    printer.result(json.dumps({"items": [{"venue": "polymarket", "market_id": "0x" + "ab" * 40}]}))
    lines = out.getvalue().splitlines()
    assert len(lines) == 2 and all(len(line) <= 60 and line.endswith("...") for line in lines)


def test_the_recording_is_140_wide():
    assert demo.WIDTH == 140


def test_a_long_answer_is_wrapped_at_word_boundaries_with_a_seven_space_indent():
    words = [f"word{n}" for n in range(60)]
    out = io.StringIO()
    demo.Printer(out, width=40).answer(" ".join(words))
    lines = out.getvalue().splitlines()
    assert len(lines) > 3
    assert lines[0].startswith("Agent: word0 ") and all(line.startswith("       word") for line in lines[1:])
    assert all(len(line) <= 39 for line in lines)
    assert " ".join(line.strip().removeprefix("Agent: ") for line in lines).split() == words, (
        "no word is split"
    )


def test_each_wrapped_line_of_the_answer_is_coloured_on_a_terminal():
    class Terminal(io.StringIO):
        def isatty(self):
            return True

    out = Terminal()
    demo.Printer(out, width=30).answer("one two three four five six seven eight nine ten eleven twelve")
    lines = out.getvalue().splitlines()
    assert len(lines) > 1 and all(
        line.startswith("\x1b[1;32m") and line.endswith("\x1b[0m") for line in lines
    )


def test_a_long_answer_through_the_agent_fits_the_recording_and_follows_the_rules():
    answer = " ".join(["Kalshi quotes the yes ask at 0.43 and Polymarket quotes it at 0.45."] * 4)
    status, lines = run(model=scripted(AIMessage(content=answer)))
    assert status == 0 and len(lines) > 1
    assert lines[0].startswith("Agent: ") and all(line.startswith("       ") for line in lines[1:])
    assert max(len(line) for line in lines) <= demo.WIDTH
    assert demo.findings("\n".join(lines)) == []


def test_no_answer_is_an_error():
    status, lines = run(
        model=scripted(call("skewtape_get_matched_event", {"event_id": EVENT}, 1), AIMessage(content=""))
    )
    assert status == 1 and lines[-1] == "error: the agent gave no answer"


def test_missing_keys_are_named_and_nothing_is_built(capsys):
    assert demo.main([QUESTION], env={"ANTHROPIC_API_KEY": "sk-ant-test-fedcba9876543210"}) == 2
    assert capsys.readouterr().err == "set SKEWTAPE_API_KEY in the environment\n"
    assert demo.main([QUESTION], env={}) == 2
    assert capsys.readouterr().err == "set SKEWTAPE_API_KEY and ANTHROPIC_API_KEY in the environment\n"


def test_the_question_may_be_given_without_quotes_and_a_hint_goes_to_the_instructions():
    seen = {}
    real = demo.build_agent

    def spy(model, toolkit, hint=""):
        seen["hint"] = hint
        return real(model, toolkit, hint)

    demo.build_agent = spy
    try:
        run(
            model=scripted(AIMessage(content="ok")),
            argv=["Is", "it", "so?", "--hint", f"The event is {EVENT}."],
        )
    finally:
        demo.build_agent = real
    assert seen["hint"] == f"The event is {EVENT}."


def test_the_agent_lists_the_events_without_a_resolution_filter_and_says_when_the_rules_differ():
    prompt = " ".join(demo.SYSTEM_PROMPT.split())
    assert "set no other filter" in prompt, "an event whose rules differ is listed too"
    assert "resolution_equal true" not in prompt
    assert (
        "If resolution_equal is false, say in your answer that the two markets resolve differently" in prompt
    )
    assert "question_canonical" in prompt and "order desc" in prompt


def test_the_instructions_name_real_tools_and_the_default_model_is_sonnet():
    tools = {t.name for t in SkewtapeToolkit(client=FakeApi().client()).get_tools()}
    named = set(demo.re.findall(r"skewtape_[a-z_]+", demo.SYSTEM_PROMPT))
    assert named and named <= tools, named - tools
    assert demo.MODEL == "claude-sonnet-5-5"


def test_brief_names_rows_and_cuts_the_rest():
    assert demo.brief(json.dumps({"items": [], "more": False})) == "0 rows"
    assert demo.brief(
        json.dumps({"items": [{"event_id": "e1"}, {"venue": "v", "market_id": "m"}], "more": True})
    ) == ("2 rows (more): e1, v m")
    assert demo.brief("error unauthorized: no API key") == "error unauthorized: no API key"
    assert demo.brief(json.dumps({"a": 1})) == '{"a":1}'
    printer = demo.Printer(io.StringIO(), width=30)
    assert len(printer.cut("x " * 50, 27)) == 27 and printer.cut("x " * 50, 27).endswith("...")


def test_the_text_of_a_message_is_a_string_or_blocks():
    assert demo.text_of("plain") == "plain"
    assert (
        demo.text_of(
            [{"type": "text", "text": "a"}, {"type": "tool_use", "id": "x"}, {"type": "text", "text": "b"}]
        )
        == "ab"
    )


def without_rules_region(text: str) -> str:
    """The demo file without the region that names the banned words, which it must, to check for them."""
    start, end = text.index("# writing rules: begin"), text.index("# writing rules: end")
    return text[:start] + text[end:]


def test_the_demo_and_the_recorder_obey_the_copy_rules():
    record_answers = load("scripts/record_answers.py", "record_answers")
    demo_text = without_rules_region((ROOT / "examples/demo_agent.py").read_text())
    assert record_answers.copy_problems(demo_text) == []
    assert record_answers.copy_problems((ROOT / "scripts/record_cast.py").read_text()) == []
    assert record_answers.copy_problems(demo.SYSTEM_PROMPT) == []


def test_the_agent_is_told_every_banned_word_and_the_check_flags_each_of_them():
    for word in demo.BANNED_WORDS:
        assert word in demo.RULES_PROMPT
        assert demo.findings(f"It is a {word} today."), word
        assert demo.findings(f"It is a {word.upper()} today."), word
    assert (
        "em dashes" in demo.RULES_PROMPT and "lowercase" in demo.RULES_PROMPT and "emoji" in demo.RULES_PROMPT
    )


def test_the_rules_find_dashes_emoji_the_brand_and_counts_of_venues():
    assert demo.findings("Kalshi \u2014 0.43") == ["a dash"]
    assert demo.findings("0.43 \u2013 0.45") == ["a dash"]
    assert demo.findings("a \U0001f600 face") == ["an emoji"]
    assert demo.findings("Skewtape and SKEWTAPE") == [
        "SKEWTAPE (write skewtape)",
        "Skewtape (write skewtape)",
    ]
    counted = ["two venues", "8 venues", "both venues", "several prediction venues", "Many venues"]
    for text in counted:
        assert demo.findings(f"on {text} now") == [text.lower()], text
    assert (
        demo.findings(
            "Kalshi and Polymarket, each venue's yes ask, from skewtape, st_evt_00306, KXFEDDECISION-27JAN-H26"
        )
        == []
    )
    assert demo.findings("a win") == ["win"] and demo.findings("winning bets") == ["bets", "winning"]
    assert demo.findings("0xabc123edge") == [] and demo.findings("knowledge, tipsy, wind, owner") == []


def test_tidy_takes_out_what_breaks_the_rules():
    assert demo.tidy("a \u2014 b \u2013 c") == "a, b, c"
    assert demo.tidy("Skewtape: two venues, the odds") == "skewtape: ..., the ..."
    assert demo.findings(demo.tidy("Skewtape \u2014 two venues, winning \U0001f600 odds")) == []


def test_a_tool_line_with_a_dash_or_a_banned_word_is_printed_clean():
    out = io.StringIO()
    printer = demo.Printer(out)
    printer.result(json.dumps({"items": [{"venue": "kalshi", "market_id": "KX-win"}, {"event_id": "e"}]}))
    printer.result("error: the rate \u2014 as the odds say")
    printer.call("skewtape_search_markets", {"q": "who will win \u2014 the vote"})
    text = out.getvalue()
    assert text.count("\n") == 3 and demo.findings(text) == []
    assert "..." in text and ", " in text


def test_an_answer_that_breaks_the_rules_is_rewritten_by_the_model_and_printed_as_the_rewrite():
    model = scripted(
        call("skewtape_get_matched_event", {"event_id": EVENT}, 1),
        AIMessage(content="Kalshi is 0.43 \u2014 Polymarket is 0.45 on both venues."),
        AIMessage(content="Kalshi is 0.43. Polymarket is 0.45."),
    )
    status, lines = run(model=model)
    assert status == 0 and lines[-1] == "Agent: Kalshi is 0.43. Polymarket is 0.45."


def test_an_answer_that_still_breaks_the_rules_after_two_rewrites_is_printed_clean():
    bad = "The odds \u2014 two venues."
    model = scripted(
        call("skewtape_get_matched_event", {"event_id": EVENT}, 1),
        AIMessage(content=bad),
        AIMessage(content=bad),
        AIMessage(content=bad),
    )
    status, lines = run(model=model)
    assert status == 0 and lines[-1] == "Agent: The ..., ...."
    assert demo.findings("\n".join(lines)) == []


ASKED: list = []


class CountingModel(ScriptedModel):
    """A scripted model that notes each time it is asked."""

    def invoke(self, input, config=None, **kwargs):
        ASKED.append(input)
        return super().invoke(input, config, **kwargs)


def test_a_clean_answer_is_not_rewritten():
    ASKED.clear()
    script = the_script()
    status, _ = run(model=CountingModel(messages=script.messages))
    assert status == 0
    assert len(ASKED) == 5, "four tool calls and the answer: the model is not asked again to rewrite"


def test_the_whole_run_passes_the_rules_as_the_site_checks_them():
    status, lines = run()
    assert status == 0
    plain = re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(lines))
    assert demo.findings(plain) == []


def test_the_recorder_records_the_demo_run_with_no_key_in_the_file(tmp_path):
    """The two together: the demo in a pseudo-terminal, as it is run for the recording, keys in its environment."""
    record_cast = load("scripts/record_cast.py", "record_cast")
    out = tmp_path / "demo.cast"
    runner = Path(__file__).parent / "demo_fake_run.py"
    env = {**KEYS, "PATH": "/usr/bin:/bin", "PYTHONPATH": str(Path(__file__).parent)}
    status = record_cast.record(
        [sys.executable, str(runner), QUESTION],
        out,
        title="test",
        idle_limit=1.5,
        env=env,
        show="python examples/demo_agent.py",
    )
    text = out.read_text()
    assert status == 0
    assert not any(v in text for v in KEYS.values())
    assert "Agent: Kalshi's yes ask is 0.43" in text and "$ python examples/demo_agent.py" in text
    frames = [json.loads(line) for line in text.splitlines()[1:]]
    assert demo.findings(re.sub(r"\x1b\[[0-9;]*m", "", "".join(f[2] for f in frames))) == [], (
        "what the site checks"
    )
    header = json.loads(text.splitlines()[0])
    assert (header["width"], header["title"], isinstance(header["timestamp"], int)) == (100, "test", True)
