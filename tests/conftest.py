"""Explicit opt-in for tests that transcribe real audio or contact providers."""
import os
from pathlib import Path

import pytest


@pytest.fixture
def real_audio_path():
    if os.getenv("RUN_REAL_TRANSCRIPTION_TESTS") != "1":
        pytest.skip("Set RUN_REAL_TRANSCRIPTION_TESTS=1 and TEST_AUDIO_PATH for live audio tests")
    configured = os.getenv("TEST_AUDIO_PATH")
    if not configured or not Path(configured).is_file():
        pytest.fail("TEST_AUDIO_PATH must point to an existing audio recording")
    return Path(configured)
