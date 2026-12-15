#!/usr/bin/env python3
"""Record a command's terminal output as an asciinema v2 .cast file. Python standard library only.

Made with skewtape (https://skewtape.com): prediction-market data for builders.

    python scripts/record_cast.py -o demo.cast --title "An AI agent querying skewtape" --idle-limit 1.5 \\
        --show 'python examples/demo_agent.py "..."' -- python examples/demo_agent.py "..."

The command runs in a pseudo-terminal of the size given (100 by 28 by default), so it sees a terminal and its
output has the colours and line breaks it has on a screen. The file is one JSON header line and one
[seconds, "o", text] line for each piece of output, at the time it came. --idle-limit caps the wait before any
piece, so a pause for a slow answer plays as at most that long.
--fit then scales all the times by one factor, so the whole plays in that many seconds (30, say), whatever the
run took.

The environment is never written. The header holds only the version, size, time and title, and not the command
line. The command's own output can still print a secret, so any value of an environment variable whose name
holds KEY, TOKEN, SECRET, PASSWORD or CREDENTIAL (and is 6 characters or more) is replaced by *** in the file,
even when the command writes it in two pieces. --show writes a prompt line, with the text you give and nothing
taken from the real command, at the start.

The exit status is the command's (124 when --timeout killed it). The file is written either way.
"""

from __future__ import annotations

import argparse
import codecs
import fcntl
import json
import os
import pty
import re
import select
import struct
import subprocess
import sys
import termios
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

KILL = 9  # what kill -9 sends: the end of a command that ran too long
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", re.IGNORECASE)
MASK = "***"


def secrets_of(env: Mapping[str, str]) -> list[str]:
    """The values in env that are secrets by their names, longest first."""
    values = {v for k, v in env.items() if SECRET_NAME.search(k) and len(v) >= 6}
    return sorted(values, key=len, reverse=True)


class Redactor:
    """Replaces secrets in a stream of text, also a secret that arrives in two pieces: the end of what has come,
    as long as a secret less one, is held back until the next piece shows whether a secret goes on."""

    def __init__(self, secrets: Sequence[str]):
        self.secrets = list(secrets)
        self.hold = max((len(s) for s in self.secrets), default=1) - 1
        self.pending = ""

    def feed(self, text: str) -> str:
        data = self.pending + text
        for secret in self.secrets:
            data = data.replace(secret, MASK)
        keep = 0
        if self.hold:
            keep = min(self.hold, len(data))
            # Hold only an end that starts a secret; the rest cannot, so it goes out now.
            while keep and not any(s.startswith(data[-keep:]) for s in self.secrets):
                keep -= 1
        self.pending = data[len(data) - keep :] if keep else ""
        return data[: len(data) - keep] if keep else data

    def flush(self) -> str:
        data, self.pending = self.pending, ""
        return data


class Timeline:
    """Turns the time each piece of output arrived into the time it plays at, with each wait capped."""

    def __init__(self, idle_limit: float | None):
        self.idle_limit = idle_limit
        self.last = 0.0
        self.skipped = 0.0

    def at(self, raw: float) -> float:
        gap = raw - self.last
        if self.idle_limit is not None and gap > self.idle_limit:
            self.skipped += gap - self.idle_limit
        self.last = raw
        return round(raw - self.skipped, 6)


def stop(pid: int) -> None:
    """End the command's whole group. A group that has already ended is not an error: macOS answers EPERM for
    one whose leader has gone, Linux ESRCH."""
    try:
        os.killpg(pid, KILL)
    except (ProcessLookupError, PermissionError):
        pass


def header(width: int, height: int, title: str) -> dict[str, object]:
    return {"version": 2, "width": width, "height": height, "timestamp": int(time.time()), "title": title}


def record(
    command: Sequence[str],
    output: Path,
    *,
    title: str,
    width: int = 100,
    height: int = 28,
    idle_limit: float | None = None,
    fit: float | None = None,
    timeout: float | None = 180,
    show: str | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """Run command in a pseudo-terminal and write the cast to output; return its exit status."""
    child_env = dict(os.environ if env is None else env)
    child_env.update({"TERM": "xterm-256color", "COLUMNS": str(width), "LINES": str(height)})
    redactor = Redactor(secrets_of(child_env))
    timeline = Timeline(idle_limit)
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    frames: list[tuple[float, str]] = []

    def write(at: float, text: str) -> None:
        if text:
            frames.append((at, text))

    def save() -> None:
        last = frames[-1][0] if frames else 0.0
        scale = fit / last if fit and last > 0 else 1.0  # --fit: the whole plays in that many seconds
        with output.open("w", encoding="utf-8") as cast:
            cast.write(json.dumps(header(width, height, title)) + "\n")
            for at, text in frames:
                cast.write(json.dumps([round(at * scale, 6), "o", text], ensure_ascii=False) + "\n")
        print(f"wrote {len(frames)} frames, {last * scale:.1f} s, to {output}", file=sys.stderr)

    try:
        if show is not None:
            write(0.0, redactor.feed(f"$ {show}\r\n"))
        master, slave = pty.openpty()
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))
        try:
            proc = subprocess.Popen(  # its own session, so a kill reaches everything it started
                list(command), stdin=slave, stdout=slave, stderr=slave, env=child_env, start_new_session=True
            )
        except OSError as error:
            os.close(master)
            write(0.0, f"cannot run {command[0]}: {error.strerror}\r\n")
            return 127
        finally:
            os.close(slave)  # this process keeps only the master end
        started = time.monotonic()
        killed = False
        try:
            while True:
                if timeout is not None and time.monotonic() - started > timeout and not killed:
                    stop(proc.pid)
                    killed = True
                ready, _, _ = select.select([master], [], [], 0.1)
                if not ready:
                    if proc.poll() is not None:
                        break
                    continue
                try:
                    data = os.read(master, 65536)
                except OSError:  # the command closed its end: Linux says EIO
                    break
                if not data:
                    break
                write(timeline.at(time.monotonic() - started), redactor.feed(decoder.decode(data)))
        finally:
            os.close(master)
            if proc.poll() is None:  # stopped from here (Ctrl-C): the command does not outlive the recording
                stop(proc.pid)
            status = proc.wait()
        tail = redactor.feed(decoder.decode(b"", final=True)) + redactor.flush()
        write(timeline.at(time.monotonic() - started), tail)
        return 124 if killed else (status if status >= 0 else 128 - status)
    finally:
        save()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Record a command in a pseudo-terminal as an asciinema v2 .cast file.",
        usage="record_cast.py [options] -- COMMAND [ARGS...]",
    )
    parser.add_argument("-o", "--output", type=Path, default=Path("recording.cast"), help="the file to write")
    parser.add_argument("--title", default="skewtape", help="the title in the header")
    parser.add_argument("--width", type=int, default=100)
    parser.add_argument("--height", type=int, default=28)
    parser.add_argument(
        "--idle-limit", type=float, metavar="SECONDS", help="cap any wait at this long, such as 1.5"
    )
    parser.add_argument(
        "--fit",
        type=float,
        metavar="SECONDS",
        help="after --idle-limit, scale all the times so the whole plays in this long, such as 30",
    )
    parser.add_argument(
        "--timeout", type=float, default=180, metavar="SECONDS", help="kill the command after this long"
    )
    parser.add_argument("--show", metavar="TEXT", help="start with a prompt line: $ TEXT")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="after --")
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the command after --")
    status = record(
        command,
        args.output,
        title=args.title,
        width=args.width,
        height=args.height,
        idle_limit=args.idle_limit,
        fit=args.fit,
        timeout=args.timeout,
        show=args.show,
    )
    if status:
        print(f"the command ended with status {status}: the file holds what it printed", file=sys.stderr)
    return status


if __name__ == "__main__":
    sys.exit(main())
