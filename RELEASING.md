# Releasing langchain-skewtape

A release is a tag. PyPI trusts this repository's `publish.yml` workflow by trusted publishing, the pattern of skewtape's own SDKs, so no token is stored anywhere.

## One time, on PyPI

PyPI, Account settings, Publishing, "Add a new pending publisher", GitHub tab. A pending publisher reserves nothing until the first publish.

| Field | Value |
|---|---|
| PyPI project name | `langchain-skewtape` |
| Owner | `skewtape` |
| Repository name | `langchain-skewtape` |
| Workflow name | `publish.yml` |
| Environment name | `pypi` |

GitHub creates the `pypi` environment on its first use. Protection rules on it (a required reviewer, tags only) are optional.

## A release

1. Set `version` in `pyproject.toml`, run `uv lock` (the lock holds the package's own version, and the release's tests run `uv run --locked`; CI's `lock` job fails on a stale one), and merge both by pull request.
2. Tag the merge commit and push the tag:

```bash
git tag -a v0.1.0 -m "langchain-skewtape 0.1.0"
```

```bash
git push origin v0.1.0
```

3. The workflow runs on the tag.
   - The `build` job has no token in reach. It checks that the tag is the version in `pyproject.toml`, runs the tests, builds the wheel and the sdist, and loads the wheel in a clean environment.
   - The `publish` job runs in the `pypi` environment and is the only one allowed to ask GitHub for an OIDC token. It runs none of the package's code: it publishes the built files with `pypa/gh-action-pypi-publish`, with attestations once the repository is public.

If the push of a tag started no run, start one on that tag:

```bash
gh workflow run publish.yml --ref v0.1.0
```

A run on a branch stops at the version check. PyPI never takes a version twice: a wrong release is fixed by the next version.

## What a release depends on

- `skewtape>=0.1.13,<0.2`: the download that checks a sha256 and the check of a folder against its `CHECKSUMS.sha256` come from skewtape's own SDK. Raise the upper bound only after the tests pass on the new minor.
- The sample date and its sha256 are pinned in `src/langchain_skewtape/sample.py`. Samples are not kept for ever: when the pinned date is gone, a new release pins the newest one.
