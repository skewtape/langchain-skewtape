"""Made with skewtape (https://skewtape.com). No network: the opener is a fake."""

import hashlib
import io
import zipfile
from urllib.error import HTTPError

import pytest

from langchain_skewtape.sample import SampleError, default_cache, fetch_sample, verify_checksums


def make_zip(files: dict[str, bytes], date: str = "2026-01-02") -> bytes:
    sums = "".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in files.items())
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in {**files, "CHECKSUMS.sha256": sums.encode()}.items():
            z.writestr(f"skewtape-sample-{date}/{name}", data)
    return buffer.getvalue()


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener_of(data: bytes, calls: list):
    def opener(request, timeout):
        calls.append(request.full_url)
        return Response(data)

    return opener


def test_fetch_checks_the_zip_and_reuses_the_folder(tmp_path):
    data = make_zip({"manifest.json": b"{}"})
    calls: list = []
    folder = fetch_sample("2026-01-02", hashlib.sha256(data).hexdigest(), tmp_path, opener_of(data, calls))
    assert (folder / "manifest.json").read_bytes() == b"{}"
    assert calls == ["https://api.skewtape.com/sample/2026-01-02"]
    fetch_sample("2026-01-02", hashlib.sha256(data).hexdigest(), tmp_path, opener_of(b"", calls))
    assert len(calls) == 1, "a folder already there is not downloaded again"


def test_fetch_refuses_another_zip(tmp_path):
    data = make_zip({"manifest.json": b"{}"})
    with pytest.raises(SampleError, match="sha256 differs"):
        fetch_sample("2026-01-02", "0" * 64, tmp_path, opener_of(data, []))
    assert not (tmp_path / "skewtape-sample-2026-01-02.zip").exists()


def test_fetch_says_when_a_sample_is_gone(tmp_path):
    def gone(request, timeout):
        raise HTTPError(request.full_url, 404, "Not Found", None, None)

    with pytest.raises(SampleError, match="not kept for ever"):
        fetch_sample("2026-01-02", None, tmp_path, gone)


def test_checksums_catch_a_changed_file(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one")
    (tmp_path / "CHECKSUMS.sha256").write_text(f"{hashlib.sha256(b'one').hexdigest()}  a.txt\n")
    assert verify_checksums(tmp_path) == 1
    (tmp_path / "a.txt").write_bytes(b"two")
    with pytest.raises(SampleError, match="a.txt"):
        verify_checksums(tmp_path)


def test_unzip_stays_inside_its_folder(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("../outside.txt", b"x")
    with pytest.raises(SampleError, match="leave the folder"):
        fetch_sample("2026-01-02", None, tmp_path / "cache", opener_of(buffer.getvalue(), []))


def fetched(tmp_path, calls):
    data = make_zip({"manifest.json": b"{}"})
    sha = hashlib.sha256(data).hexdigest()
    folder = fetch_sample("2026-01-02", sha, tmp_path, opener_of(data, calls))
    return data, sha, folder


def test_a_folder_that_is_not_the_zips_own_is_not_reused(tmp_path):
    # Another user plants a folder that is consistent with itself: its own file, and a listing that matches.
    calls: list = []
    data, sha, folder = fetched(tmp_path, calls)
    (folder / "manifest.json").write_bytes(b'{"planted": true}')
    planted = hashlib.sha256(b'{"planted": true}').hexdigest()
    (folder / "CHECKSUMS.sha256").write_text(f"{planted}  manifest.json\n")
    assert verify_checksums(folder) == 1, "the planted folder passes its own checksums"
    again = fetch_sample("2026-01-02", sha, tmp_path, opener_of(data, calls))
    assert (again / "manifest.json").read_bytes() == b"{}"
    assert len(calls) == 2, "the sample is fetched again, not trusted"


def test_a_kept_zip_that_changed_is_not_trusted(tmp_path):
    # The kept zip has the same listing as the folder but is not the zip that was checked: an entry was
    # added that the listing does not name. Only its sha256 tells.
    calls: list = []
    data, sha, _folder = fetched(tmp_path, calls)
    with zipfile.ZipFile(tmp_path / "skewtape-sample-2026-01-02.zip", "a") as z:
        z.writestr("skewtape-sample-2026-01-02/extra.txt", b"x")
    assert hashlib.sha256((tmp_path / "skewtape-sample-2026-01-02.zip").read_bytes()).hexdigest() != sha
    fetch_sample("2026-01-02", sha, tmp_path, opener_of(data, calls))
    assert len(calls) == 2
    assert hashlib.sha256((tmp_path / "skewtape-sample-2026-01-02.zip").read_bytes()).hexdigest() == sha


def test_a_folder_with_no_kept_zip_is_not_trusted(tmp_path):
    calls: list = []
    data, sha, _folder = fetched(tmp_path, calls)
    (tmp_path / "skewtape-sample-2026-01-02.zip").unlink()
    fetch_sample("2026-01-02", sha, tmp_path, opener_of(data, calls))
    assert len(calls) == 2


def test_a_changed_file_in_a_reused_folder_is_refused(tmp_path):
    calls: list = []
    data, sha, folder = fetched(tmp_path, calls)
    (folder / "manifest.json").write_bytes(b"changed")
    with pytest.raises(SampleError, match="manifest.json"):
        fetch_sample("2026-01-02", sha, tmp_path, opener_of(data, calls))


def test_the_default_cache_is_the_users_own_not_the_shared_temp_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert default_cache() == tmp_path / "xdg" / "langchain-skewtape"
    monkeypatch.delenv("XDG_CACHE_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    assert default_cache() == tmp_path / "home" / ".cache" / "langchain-skewtape"
    monkeypatch.setenv("XDG_CACHE_HOME", "relative/path")  # the spec says to ignore a relative one
    assert default_cache() == tmp_path / "home" / ".cache" / "langchain-skewtape"


def test_a_cache_folder_is_private_to_its_user(tmp_path):
    cache = tmp_path / "fresh-cache"
    data = make_zip({"manifest.json": b"{}"})
    fetch_sample("2026-01-02", None, cache, opener_of(data, []))
    assert (cache.stat().st_mode & 0o077) == 0
