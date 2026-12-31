import pytest

from app import dataset


@pytest.fixture(autouse=True)
def _fresh_stats_cache():
    dataset.clear_cache()
