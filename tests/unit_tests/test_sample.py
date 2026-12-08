"""Made with skewtape (https://skewtape.com). No network: the opener is a fake."""

import hashlib
import io
import zipfile
from urllib.error import HTTPError

import pytest

from langchain_skewtape.sample import SampleError, fetch_sample, verify_checksums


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
