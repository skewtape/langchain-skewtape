import pytest
from fixture import build_sample


@pytest.fixture
def sample_dir(tmp_path):
    """The synthetic sample, written into a temporary folder."""
    return build_sample(tmp_path / "sample")
