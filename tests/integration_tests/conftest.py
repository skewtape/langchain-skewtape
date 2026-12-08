"""Made with skewtape (https://skewtape.com)."""

import urllib.error
import urllib.request

import pytest

from langchain_skewtape.sample import PINNED_DATE, SAMPLE_URL


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@pytest.fixture(scope="session")
def live_sample_route():
    """Skip the test, with its reason, until GET /sample/{date} answers for the pinned date."""
    url = SAMPLE_URL.format(date=PINNED_DATE)
    request = urllib.request.Request(
        url, headers={"User-Agent": "langchain-skewtape tests (https://skewtape.com)"}
    )
    try:
        urllib.request.build_opener(_NoRedirect).open(request, timeout=20)
    except urllib.error.HTTPError as error:
        if 300 <= error.code < 400:
            return  # a redirect to the zip: the route is live
        if error.code == 404:
            pytest.skip(f"GET {url} answers 404: the route is not live yet, or the sample is gone")
        raise
    except OSError as error:
        pytest.skip(f"GET {url} could not be reached: {error}")
