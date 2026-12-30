"""Run: pip install pytest-homeassistant-custom-component paho-mqtt && pytest"""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    yield
