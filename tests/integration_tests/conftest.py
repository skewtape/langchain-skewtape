"""Made with skewtape (https://skewtape.com).

The network tests read the pinned sample from GET /sample/{date}. They make one download in all: the session
keeps one cache folder, so no test downloads again and none writes into the user's own cache. A route that
is down or a sample that is gone fails them: they run only when asked for (pytest -m network).
"""

import pytest


@pytest.fixture(scope="session", autouse=True)
def sample_cache(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("cache")))
        yield
