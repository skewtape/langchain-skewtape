"""Made with skewtape (https://skewtape.com). The demo agent, on a fake skewtape API and a fake model: no keys."""

import importlib.util
import io
import json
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
        call("skewtape_matched_events", {"venue": "kalshi", "resolution_equal": True, "limit": 100}, 2),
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
    assert lines[1].startswith(
        "  2 rows: kalshi KXTEST-RAIN-26NOV03, polymarket 0x8b2e5f0c4d7a19e3b6f2c8a0d4e7b"
    )
    assert lines[1].endswith("...") and len(lines[1]) <= demo.WIDTH, (
        "a long answer is cut to the recording's width"
    )
    assert lines == [
        '> skewtape_search_markets(venue="kalshi", q="rain", status=["open"])',
        lines[1],
        '> skewtape_matched_events(venue="kalshi", resolution_equal=true, limit=100)',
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


def test_the_answer_is_one_line_starting_agent_even_if_the_model_wraps_it():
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


def test_the_demo_and_the_recorder_obey_the_copy_rules():
    record_answers = load("scripts/record_answers.py", "record_answers")
    for relative in (
        "examples/demo_agent.py",
        "scripts/record_cast.py",
        "tests/unit_tests/test_demo_agent.py",
    ):
        text = (ROOT / relative).read_text()
        assert record_answers.copy_problems(text) == [], relative
    assert record_answers.copy_problems(demo.SYSTEM_PROMPT) == []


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
