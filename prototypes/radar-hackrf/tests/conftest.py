from dataclasses import replace

import pytest

from radar_hackrf.study import calibrate_background, default_scenario


@pytest.fixture(scope="session")
def base_scenario():
    return default_scenario()


@pytest.fixture(scope="session")
def background(base_scenario):
    return calibrate_background(base_scenario, 1.0)


@pytest.fixture
def empty_scenario(base_scenario):
    return replace(base_scenario, target=None, seed=7)
