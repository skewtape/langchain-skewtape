"""Made with skewtape (https://skewtape.com). The cast recorder, on small commands in a pseudo-terminal."""

import _thread
import importlib.util
import itertools
import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
spec = importlib.util.spec_from_file_location("record_cast", ROOT / "scripts" / "record_cast.py")
record_cast = importlib.util.module_from_spec(spec)
spec.loader.exec_module(record_cast)

PY = sys.executable


def cast_of(path: Path):
    lines = path.read_text().splitlines()
    return json.loads(lines[0]), [json.loads(line) for line in lines[1:]]


def record(tmp_path, code, **options):
    out = tmp_path / "x.cast"
    options.setdefault("title", "a test")
    status = record_cast.record([PY, "-c", code], out, **options)
    header, frames = cast_of(out)
    return status, header, frames, out


def test_the_file_is_an_asciinema_v2_cast_with_the_real_output(tmp_path):
    status, header, frames, _ = record(tmp_path, "import time; print('one'); time.sleep(0.4); print('two')")
    assert status == 0
    assert set(header) == {"version", "width", "height", "timestamp", "title"}, "nothing else is written"
    assert (header["version"], header["width"], header["height"], header["title"]) == (2, 100, 28, "a test")
    assert all(f[1] == "o" and isinstance(f[0], float) and isinstance(f[2], str) for f in frames)
    assert "".join(f[2] for f in frames) == "one\r\ntwo\r\n", "a terminal ends a line with CR LF"
    times = [f[0] for f in frames]
    assert times == sorted(times) and times[-1] >= 0.4, "the real timing"


def test_the_command_sees_a_terminal_of_the_size_asked_for(tmp_path):
    code = "import os, sys; print(sys.stdout.isatty(), os.get_terminal_size())"
    _, header, frames, _ = record(tmp_path, code, width=90, height=20)
    assert (header["width"], header["height"]) == (90, 20)
    assert "True os.terminal_size(columns=90, lines=20)" in "".join(f[2] for f in frames)


def test_a_long_wait_plays_as_at_most_the_idle_limit(tmp_path):
    code = "import time; print('a'); time.sleep(1.3); print('b'); time.sleep(1.3); print('c')"
    _, _, frames, _ = record(tmp_path, code, idle_limit=0.25)
    times = [f[0] for f in frames if f[2].strip()]
    assert len(times) == 3
    assert all(b - a <= 0.26 for a, b in itertools.pairwise(times)), times
    assert times[-1] < 1.0, "2.6 seconds of waiting plays in well under one"
    _, _, uncapped, _ = record(tmp_path, code)
    assert uncapped[-1][0] > 2.5


def test_fit_scales_the_whole_to_the_length_asked_for_and_leaves_the_prompt_at_zero(tmp_path):
    code = "import time; print('a', flush=True); time.sleep(0.5); print('b')"
    _, _, frames, _ = record(tmp_path, code, show="x", fit=3.0)
    assert frames[0][0] == 0.0
    assert frames[-1][0] == pytest.approx(3.0, abs=1e-6)
    times = [f[0] for f in frames]
    assert times == sorted(times)
    _, _, shorter, _ = record(tmp_path, code, fit=0.2)
    assert shorter[-1][0] == pytest.approx(0.2, abs=1e-6), "it shrinks as it stretches"


def test_fit_after_the_idle_limit_gives_a_fixed_length_for_any_run(tmp_path):
    code = "import time; print('a', flush=True); time.sleep(1.0); print('b', flush=True); time.sleep(1.0); print('c')"
    _, _, frames, _ = record(tmp_path, code, idle_limit=0.2, fit=30.0)
    assert frames[-1][0] == pytest.approx(30.0, abs=1e-6)


def test_stopping_the_recording_does_not_leave_the_command_running(tmp_path):
    marker = tmp_path / "alive"
    code = f"import time, pathlib; pathlib.Path({str(marker)!r}).write_text('1'); time.sleep(30)"
    out = tmp_path / "x.cast"
    stopper = threading.Timer(0.8, _thread.interrupt_main)
    stopper.start()
    with pytest.raises(KeyboardInterrupt):
        record_cast.record([PY, "-c", code], out, title="t")
    assert marker.exists() and out.exists(), "the command ran, and the file holds what came before the stop"


@pytest.mark.parametrize("error", [ProcessLookupError, PermissionError])
def test_a_group_that_has_already_ended_is_not_an_error(tmp_path, monkeypatch, error):
    real = record_cast.os.killpg
    calls = []

    def killpg(pid, sig):
        calls.append(pid)
        real(pid, sig)  # the command is ended, and then the system says what it says for a group that is gone
        raise error("gone")

    monkeypatch.setattr(record_cast.os, "killpg", killpg)
    status, _, frames, _ = record(
        tmp_path, "import time; print('x', flush=True); time.sleep(30)", timeout=0.5
    )
    assert status == 124 and calls and "x" in "".join(f[2] for f in frames)
    record_cast.stop(2**22)  # no such group: not an error either


def test_the_exit_status_is_the_commands_and_the_file_is_still_written(tmp_path):
    status, _, frames, _ = record(tmp_path, "print('bye'); raise SystemExit(3)")
    assert status == 3 and "bye" in "".join(f[2] for f in frames)


def test_a_command_that_runs_too_long_is_killed(tmp_path):
    status, _, frames, _ = record(
        tmp_path, "import time; print('start', flush=True); time.sleep(30)", timeout=0.7
    )
    assert status == 124 and "start" in "".join(f[2] for f in frames)


def test_a_command_that_cannot_run_says_so(tmp_path):
    out = tmp_path / "x.cast"
    status = record_cast.record(["/no/such/command"], out, title="t")
    assert status == 127
    assert "cannot run /no/such/command" in out.read_text()


def test_show_starts_with_a_prompt_line_that_is_not_the_real_command(tmp_path):
    _, _, frames, _ = record(tmp_path, "print('x')", show="python demo.py")
    assert frames[0] == [0.0, "o", "$ python demo.py\r\n"]


def test_the_environment_is_never_written(tmp_path, monkeypatch):
    monkeypatch.setenv("SKEWTAPE_API_KEY", "sk-test-0123456789abcdef")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-fedcba9876543210")
    monkeypatch.setenv("SOME_HOME_FOLDER", "/Users/someone/elsewhere")
    _, header, _, out = record(tmp_path, "print('ok')", title="a title")
    text = out.read_text()
    assert "env" not in header and "command" not in header
    for value in ("sk-test-0123456789abcdef", "sk-ant-test-fedcba9876543210", "/Users/someone/elsewhere"):
        assert value not in text
    assert "SKEWTAPE_API_KEY" not in text


def test_a_secret_the_command_prints_is_masked_even_in_two_pieces(tmp_path, monkeypatch):
    secret = "sk-test-0123456789abcdef"
    monkeypatch.setenv("SKEWTAPE_API_KEY", secret)
    code = (
        "import os, sys, time\n"
        "k = os.environ['SKEWTAPE_API_KEY']\n"
        "print('whole', k, flush=True)\n"
        "sys.stdout.write('split ' + k[:9]); sys.stdout.flush(); time.sleep(0.2)\n"
        "print(k[9:] + ' done', flush=True)\n"
        "print('a-prefix-only sk-test', flush=True)\n"
    )
    _, _, frames, out = record(tmp_path, code)
    shown = "".join(f[2] for f in frames)
    assert secret not in shown and secret not in out.read_text()
    assert "whole ***" in shown and "split *** done" in shown
    assert "a-prefix-only sk-test" in shown, "text that only starts like a secret is kept"


def test_the_redactor_holds_only_what_could_be_a_secret_and_flushes_the_rest():
    r = record_cast.Redactor(["secretvalue"])
    assert r.feed("hello ") == "hello "
    assert r.feed("see secre") == "see "
    assert r.feed("tvalue!") == "***!"
    assert r.feed("end secr") == "end "
    assert r.flush() == "secr"
    assert record_cast.Redactor([]).feed("anything") == "anything"


def test_the_secret_names_and_the_short_values():
    env = {"MY_API_KEY": "abcdefgh", "SOME_TOKEN": "xy", "PATH": "/usr/bin", "DB_PASSWORD": "longpassword"}
    assert record_cast.secrets_of(env) == ["longpassword", "abcdefgh"], (
        "longest first; short values are not secrets"
    )


def test_the_command_line_writes_the_file(tmp_path, capsys):
    out = tmp_path / "cli.cast"
    status = record_cast.main(
        [
            "-o",
            str(out),
            "--title",
            "from the command line",
            "--idle-limit",
            "1.5",
            "--show",
            "echo",
            "--",
            PY,
            "-c",
            "print('hi')",
        ]
    )
    assert status == 0
    header, frames = cast_of(out)
    assert header["title"] == "from the command line" and frames[0][2] == "$ echo\r\n"
    assert "wrote" in capsys.readouterr().err
    assert record_cast.main(["-o", str(out), "--", PY, "-c", "raise SystemExit(4)"]) == 4
    assert "the command ended with status 4" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        record_cast.main(["-o", str(out)])
