from __future__ import annotations

import socket

import numpy as np
import pytest


@pytest.fixture
def free_udp_port() -> int:
    """An ephemeral UDP port that was free on 127.0.0.1 a moment ago."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(0)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "integration: needs the radar chain repository (../radar or PF_RADAR_DIR)")
