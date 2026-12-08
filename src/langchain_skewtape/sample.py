"""Fetch and check one dated skewtape sample.

Made with skewtape (https://skewtape.com): prediction-market data for builders.

A sample is one zip of Parquet files, free, with no key and no account. Each is
named after its date and is not kept for ever, so this module pins one date and
the sha256 of its zip: the bytes it reads are the bytes this code was written
against. The newest sample is only asked for to say what is newest.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import zipfile
from pathlib import Path

import httpx
from skewtape import ChecksumError, SkewtapeError, download_file, verify_checksums

PINNED_DATE = "2026-12-07"
PINNED_SHA256 = "e495bcf95f226dfdaec974f2f17188a60bbd9cd7faff1d03763f7e309eaf3a24"

# SKEWTAPE_SAMPLE_URL replaces the address, for a mirror or a test server; {date} is the sample's date.
SAMPLE_URL = os.environ.get("SKEWTAPE_SAMPLE_URL", "https://api.skewtape.com/sample/{date}")
LATEST_URL = "https://api.skewtape.com/sample/latest"

_DATE = re.compile(r"/sample/(\d{4}-\d{2}-\d{2})/")
_USER_AGENT = "langchain-skewtape (https://skewtape.com)"


class SampleError(Exception):
    """The sample could not be fetched, or is not the one this code was written against."""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_folder(folder: Path) -> int:
    """Check every file of an unzipped sample against its CHECKSUMS.sha256 with skewtape's own
    verify_checksums; returns how many it checked. Its errors are this module's SampleError."""
    try:
        checked = verify_checksums(folder)
    except FileNotFoundError as e:
        raise SampleError(f"{e.filename} is missing") from e
    except ChecksumError as e:
        raise SampleError(f"{e.path.name} does not match CHECKSUMS.sha256") from e
    except SkewtapeError as e:
        raise SampleError(str(e)) from e
    if not checked:
        raise SampleError("CHECKSUMS.sha256 lists no file")
    return len(checked)


def _safe_extract(archive: zipfile.ZipFile, dest: Path) -> None:
    root = dest.resolve()
    for name in archive.namelist():
        if not (root / name).resolve().is_relative_to(root):
            raise SampleError(f"{name} would leave the folder it is unzipped into")
    archive.extractall(dest)


def default_cache() -> Path:
    """A folder of the user's own, $XDG_CACHE_HOME or ~/.cache: never the temp folder every user shares."""
    base = os.environ.get("XDG_CACHE_HOME", "")
    root = Path(base) if base and os.path.isabs(base) else Path.home() / ".cache"
    return root / "langchain-skewtape"


def _is_the_zips_own(folder: Path, archive: Path, sha256: str | None) -> bool:
    """Whether a folder unzipped earlier is the one its zip holds: the zip is still there and still has
    sha256, and the folder's CHECKSUMS.sha256 is the zip's own copy. Its files are checked against that
    listing next, so another user's folder, however consistent with itself, is not reused."""
    try:
        if not archive.is_file() or (sha256 is not None and sha256_of(archive) != sha256):
            return False
        with zipfile.ZipFile(archive) as z:
            listing = z.read(f"{folder.name}/CHECKSUMS.sha256")
        return (folder / "CHECKSUMS.sha256").read_bytes() == listing
    except (OSError, KeyError, zipfile.BadZipFile):
        return False


def fetch_sample(
    date: str = PINNED_DATE,
    sha256: str | None = PINNED_SHA256,
    cache: Path | None = None,
    client: httpx.Client | None = None,
) -> Path:
    """Download the sample of a date (once: a folder already there is reused only when it is its kept zip's
    own), check its zip against sha256 and its files against CHECKSUMS.sha256, and return the folder holding
    the Parquet files. The download and both checks are skewtape's own (download_file, verify_checksums)."""
    cache = cache or default_cache()
    folder = cache / f"skewtape-sample-{date}"
    archive = cache / f"skewtape-sample-{date}.zip"
    if not _is_the_zips_own(folder, archive, sha256):
        cache.mkdir(parents=True, exist_ok=True, mode=0o700)
        own = client is None
        client = client or httpx.Client(
            headers={"User-Agent": _USER_AGENT}, follow_redirects=True, timeout=httpx.Timeout(60.0)
        )
        try:
            # A kept zip that already has sha256 is not downloaded again; a wrong download is deleted.
            download_file(SAMPLE_URL.format(date=date), archive, sha256=sha256, client=client)
        except ChecksumError as e:
            raise SampleError(
                f"the zip of {date} is not the one this code was written against (sha256 differs)"
            ) from e
        except SkewtapeError as e:
            if e.status == 404:
                raise SampleError(f"no sample for {date}: samples are not kept for ever") from e
            raise SampleError(f"the sample of {date} could not be fetched: HTTP {e.status}") from e
        except httpx.HTTPError as e:
            raise SampleError(f"the sample of {date} could not be fetched: {e}") from e
        finally:
            if own:
                client.close()
        shutil.rmtree(folder, ignore_errors=True)
        with zipfile.ZipFile(archive) as z:
            _safe_extract(z, cache)
    check_folder(folder)
    return folder


def newest_sample_date(timeout: float = 20.0) -> str | None:
    """The date of the newest sample, read from where /sample/latest redirects to, without downloading it."""
    try:
        response = httpx.get(
            LATEST_URL, headers={"User-Agent": _USER_AGENT}, follow_redirects=False, timeout=timeout
        )
    except httpx.HTTPError:
        return None
    match = _DATE.search(response.headers.get("location", ""))
    return match.group(1) if match else None
