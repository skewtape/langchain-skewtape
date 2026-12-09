"""Made with skewtape (https://skewtape.com). The release setup, checked as files: no network, no token."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
PUBLISH = (ROOT / ".github" / "workflows" / "publish.yml").read_text()


def jobs_of(text: str) -> dict[str, str]:
    """The text of each job of a workflow, by name."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z][\w-]*):\n", body)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_every_action_of_every_workflow_is_pinned_by_its_commit():
    uses = [(f.name, line) for f in WORKFLOWS for line in f.read_text().splitlines() if "uses:" in line]
    assert uses
    for name, line in uses:
        assert re.search(r"uses:\s*\S+@[0-9a-f]{40}\b", line), f"{name}: {line.strip()} is not pinned by sha"


def test_only_the_publish_job_may_ask_for_the_oidc_token():
    assert PUBLISH.count("id-token: write") == 1
    jobs = jobs_of(PUBLISH)
    assert "id-token: write" in jobs["publish"]
    assert "id-token" not in jobs["build"]
    assert "permissions:\n  contents: read\n" in PUBLISH, "the workflow's default is read only"
    for f in WORKFLOWS:
        if f.name != "publish.yml":
            assert "id-token" not in f.read_text()


def test_the_publish_job_runs_none_of_the_packages_code():
    publish = jobs_of(PUBLISH)["publish"]
    assert "run:" not in publish
    assert "checkout" not in publish
    assert "pypa/gh-action-pypi-publish@" in publish
    assert "environment:\n      name: pypi\n" in publish, "the environment, not a step that says pypi"
    assert "needs: [build]" in publish


def test_the_build_job_checks_the_tag_and_holds_no_token():
    build = jobs_of(PUBLISH)["build"]
    assert "GITHUB_REF_TYPE" in build and "GITHUB_REF_NAME" in build
    assert 'if [ "${got}" != "${want}" ]; then' in build, "the tag is compared with the version"
    assert 'tomllib.load(open("pyproject.toml", "rb"))' in build
    assert "secrets." not in PUBLISH
    assert "uv build" in build and "pytest" in build


def test_the_workflow_runs_on_a_version_tag():
    assert re.search(r'on:\n  push:\n    tags:\n      - "v\*\.\*\.\*"', PUBLISH)


def test_the_package_depends_on_skewtapes_sdk_and_names_its_repository():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert "skewtape[stream]>=0.1.13,<0.2" in project["dependencies"]
    assert project["urls"]["Source"] == "https://github.com/skewtape/langchain-skewtape"
    assert re.fullmatch(r"\d+\.\d+\.\d+", project["version"])


def test_releasing_md_holds_the_publisher_form():
    text = (ROOT / "RELEASING.md").read_text()
    for field in ("`langchain-skewtape`", "`skewtape`", "`publish.yml`", "`pypi`"):
        assert field in text


def test_the_release_tests_the_locked_versions():
    assert "uv run --locked" in jobs_of(PUBLISH)["build"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    packages = {p["name"]: p for p in lock["package"]}
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert packages["langchain-skewtape"]["version"] == project["version"], (
        "run uv lock after a version change"
    )
    assert tuple(int(n) for n in packages["skewtape"]["version"].split(".")) >= (0, 1, 13)
    assert "uv lock --check" in (ROOT / ".github" / "workflows" / "ci.yml").read_text()
