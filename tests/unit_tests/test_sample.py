"""Made with skewtape (https://skewtape.com). No network: the client's transport is a fake."""

import hashlib
import io
import zipfile

import httpx
import pytest

from langchain_skewtape import sample as sample_module
from langchain_skewtape.sample import (
    SampleError,
    check_folder,
    default_cache,
    fetch_sample,
    newest_sample_date,
)


def make_zip(files: dict[str, bytes], date: str = "2026-01-02") -> bytes:
    sums = "".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in files.items())
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in {**files, "CHECKSUMS.sha256": sums.encode()}.items():
            z.writestr(f"skewtape-sample-{date}/{name}", data)
    return buffer.getvalue()


def client_of(answer, calls: list) -> httpx.Client:
    """A client whose server is the function answer(request) -> Response; each request's URL is noted."""

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return answer(request)

    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def serving(data: bytes, calls: list) -> httpx.Client:
    return client_of(lambda request: httpx.Response(200, content=data), calls)


def test_fetch_checks_the_zip_and_reuses_the_folder(tmp_path):
    data = make_zip({"manifest.json": b"{}"})
    calls: list = []
    sha = hashlib.sha256(data).hexdigest()
    folder = fetch_sample("2026-01-02", sha, tmp_path, serving(data, calls))
    assert (folder / "manifest.json").read_bytes() == b"{}"
    assert calls == ["https://api.skewtape.com/sample/2026-01-02"]
    fetch_sample("2026-01-02", sha, tmp_path, serving(b"", calls))
    assert len(calls) == 1, "a folder already there is not downloaded again"


def test_fetch_follows_the_redirect_to_the_zip(tmp_path):
    data = make_zip({"manifest.json": b"{}"})
    calls: list = []

    def answer(request):
        if request.url.host == "api.skewtape.com":
            return httpx.Response(302, headers={"Location": "https://files.example/sample.zip"})
        return httpx.Response(200, content=data)

    folder = fetch_sample("2026-01-02", hashlib.sha256(data).hexdigest(), tmp_path, client_of(answer, calls))
    assert (folder / "manifest.json").exists()
    assert calls == ["https://api.skewtape.com/sample/2026-01-02", "https://files.example/sample.zip"]


def test_fetch_refuses_another_zip(tmp_path):
    data = make_zip({"manifest.json": b"{}"})
    with pytest.raises(SampleError, match="sha256 differs"):
        fetch_sample("2026-01-02", "0" * 64, tmp_path, serving(data, []))
    assert not (tmp_path / "skewtape-sample-2026-01-02.zip").exists()
    assert not (tmp_path / "skewtape-sample-2026-01-02.zip.part").exists()


def test_fetch_says_when_a_sample_is_gone(tmp_path):
    client = client_of(lambda request: httpx.Response(404), [])
    with pytest.raises(SampleError, match="not kept for ever"):
        fetch_sample("2026-01-02", None, tmp_path, client)


def test_fetch_names_another_server_error(tmp_path):
    client = client_of(lambda request: httpx.Response(503), [])
    with pytest.raises(SampleError, match="HTTP 503"):
        fetch_sample("2026-01-02", None, tmp_path, client)


def test_fetch_names_a_host_that_cannot_be_reached(tmp_path):
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(SampleError, match="could not be fetched"):
        fetch_sample("2026-01-02", None, tmp_path, client_of(down, []))


def test_the_checksums_of_a_folder_are_checked_by_skewtape(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one")
    (tmp_path / "CHECKSUMS.sha256").write_text(f"{hashlib.sha256(b'one').hexdigest()}  a.txt\n")
    assert check_folder(tmp_path) == 1
    (tmp_path / "a.txt").write_bytes(b"two")
    with pytest.raises(SampleError, match="a.txt"):
        check_folder(tmp_path)


def test_a_folder_with_a_bad_listing_is_refused(tmp_path):
    (tmp_path / "CHECKSUMS.sha256").write_text(f"{'0' * 64}  gone.txt\n")
    with pytest.raises(SampleError, match="gone.txt"):
        check_folder(tmp_path)
    (tmp_path / "CHECKSUMS.sha256").write_text("\n")
    with pytest.raises(SampleError, match="lists no file"):
        check_folder(tmp_path)
    (tmp_path / "CHECKSUMS.sha256").write_text(f"{'0' * 64}  ../outside.txt\n")
    with pytest.raises(SampleError, match="outside the folder"):
        check_folder(tmp_path)
    (tmp_path / "CHECKSUMS.sha256").unlink()
    with pytest.raises(SampleError, match="CHECKSUMS.sha256"):
        check_folder(tmp_path)


def test_unzip_stays_inside_its_folder(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("../outside.txt", b"x")
    with pytest.raises(SampleError, match="leave the folder"):
        fetch_sample("2026-01-02", None, tmp_path / "cache", serving(buffer.getvalue(), []))
    assert not (tmp_path / "outside.txt").exists()


def fetched(tmp_path, calls):
    data = make_zip({"manifest.json": b"{}"})
    sha = hashlib.sha256(data).hexdigest()
    folder = fetch_sample("2026-01-02", sha, tmp_path, serving(data, calls))
    return data, sha, folder


def test_a_folder_that_is_not_the_zips_own_is_not_reused(tmp_path):
    # Another user plants a folder that is consistent with itself: its own file, and a listing that matches.
    calls: list = []
    data, sha, folder = fetched(tmp_path, calls)
    (folder / "manifest.json").write_bytes(b'{"planted": true}')
    planted = hashlib.sha256(b'{"planted": true}').hexdigest()
    (folder / "CHECKSUMS.sha256").write_text(f"{planted}  manifest.json\n")
    assert check_folder(folder) == 1, "the planted folder passes its own checksums"
    again = fetch_sample("2026-01-02", sha, tmp_path, serving(data, calls))
    assert (again / "manifest.json").read_bytes() == b"{}", "the folder is unzipped again from the kept zip"
    assert len(calls) == 1, "the kept zip has the pinned sha256, so nothing is downloaded"


def test_a_kept_zip_that_changed_is_not_trusted(tmp_path):
    # The kept zip has the same listing as the folder but is not the zip that was checked: an entry was
    # added that the listing does not name. Only its sha256 tells.
    calls: list = []
    data, sha, _folder = fetched(tmp_path, calls)
    with zipfile.ZipFile(tmp_path / "skewtape-sample-2026-01-02.zip", "a") as z:
        z.writestr("skewtape-sample-2026-01-02/extra.txt", b"x")
    assert hashlib.sha256((tmp_path / "skewtape-sample-2026-01-02.zip").read_bytes()).hexdigest() != sha
    fetch_sample("2026-01-02", sha, tmp_path, serving(data, calls))
    assert len(calls) == 2
    assert hashlib.sha256((tmp_path / "skewtape-sample-2026-01-02.zip").read_bytes()).hexdigest() == sha


def test_a_folder_with_no_kept_zip_is_not_trusted(tmp_path):
    calls: list = []
    data, sha, _folder = fetched(tmp_path, calls)
    (tmp_path / "skewtape-sample-2026-01-02.zip").unlink()
    fetch_sample("2026-01-02", sha, tmp_path, serving(data, calls))
    assert len(calls) == 2


def test_a_kept_zip_with_its_sha256_is_not_downloaded_again(tmp_path):
    # skewtape's download_file skips a file that already has the sha256 it is given.
    calls: list = []
    data, sha, folder = fetched(tmp_path, calls)
    for path in folder.iterdir():
        path.unlink()
    folder.rmdir()
    again = fetch_sample("2026-01-02", sha, tmp_path, serving(data, calls))
    assert (again / "manifest.json").read_bytes() == b"{}"
    assert len(calls) == 1


def test_a_changed_file_in_a_reused_folder_is_refused(tmp_path):
    calls: list = []
    data, sha, folder = fetched(tmp_path, calls)
    (folder / "manifest.json").write_bytes(b"changed")
    with pytest.raises(SampleError, match="manifest.json"):
        fetch_sample("2026-01-02", sha, tmp_path, serving(data, calls))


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
    fetch_sample("2026-01-02", None, cache, serving(data, []))
    assert (cache.stat().st_mode & 0o077) == 0


def test_the_newest_date_is_read_from_where_latest_redirects(monkeypatch):
    seen: dict = {}

    def get(url, **kwargs):
        seen.update(url=url, **kwargs)
        return httpx.Response(
            302,
            headers={"Location": "https://files.example/sample/2026-12-09/skewtape-sample-2026-12-09.zip"},
        )

    monkeypatch.setattr(sample_module.httpx, "get", get)
    assert newest_sample_date() == "2026-12-09"
    assert seen["url"] == "https://api.skewtape.com/sample/latest"
    assert seen["follow_redirects"] is False, "the zip itself is not downloaded"
    monkeypatch.setattr(sample_module.httpx, "get", lambda url, **kw: httpx.Response(200))
    assert newest_sample_date() is None

    def down(url, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(sample_module.httpx, "get", down)
    assert newest_sample_date() is None
