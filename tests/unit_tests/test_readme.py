"""Made with skewtape (https://skewtape.com). The README's numbers cannot drift from its own result block."""

import re
from pathlib import Path

README = (Path(__file__).parents[2] / "README.md").read_text()


def result_block() -> list[str]:
    match = re.search(r"```text\n(.*?)\n```", README, re.DOTALL)
    assert match, "the README has no result block"
    return match.group(1).splitlines()


def test_the_result_block_has_the_four_report_lines():
    lines = result_block()
    assert len(lines) == 4
    assert lines[0].startswith("skewtape sample 2026-12-22 (static, dated): ")
    assert lines[1].startswith("matched events read: ")
    assert lines[2].startswith("links resolving alike with common hours: ")
    assert lines[3].startswith("across ")


def test_the_sentence_in_cents_matches_the_block():
    lines = result_block()
    links, hours = re.search(r"common hours: (\d+); hours: (\d+)", lines[2]).groups()
    before, after = re.search(r"median gap ([\d.]+) before fees, ([\d.]+) after", lines[3]).groups()
    sentence = re.search(
        r"On the sample of 22 Dec 2026: (\d+) links across venues, (\d+) hours, and a median gap of ([\d.]+)¢ before fees and ([\d.]+)¢ after",
        README,
    )
    assert sentence, "the README's sentence in cents is missing or reworded"
    assert sentence.groups() == (links, hours, f"{float(before) * 100:.2f}", f"{float(after) * 100:.2f}")
