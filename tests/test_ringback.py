import numpy as np
import pytest

from ingestion.ringback import ringback_samples, has_ringback


def ringing(seconds=22, period=6, on=2):
    time = np.arange(seconds * 8000) / 8000
    return .2 * (np.sin(2*np.pi*440*time) + np.sin(2*np.pi*480*time)) * ((time % period) < on)


def test_standard_ringback():
    assert ringback_samples(ringing())


@pytest.mark.parametrize('samples', [np.zeros(22*8000), ringing(6), ringing(121),
                                  ringing(period=1, on=.5), ringing(period=30, on=22)])
def test_silence_short_clips_busy_and_continuous_tones_are_unknown(samples):
    assert not ringback_samples(samples)


def test_ringback_is_only_a_candidate_and_cannot_prove_absence_of_quiet_speech():
    signal = ringing()
    time = np.arange(len(signal)) / 8000
    # Voiced harmonics between rings, including quiet speech-like energy.
    speech = sum(np.sin(2*np.pi*f*time) for f in (180, 360, 720, 1080)) * .02
    signal += speech * ((time > 3) & (time < 5))
    # This is why the recovery workflow also requires a human confirmation.
    assert ringback_samples(signal)


def test_substantial_conversation_energy_rejects_ringback_candidate():
    signal = ringing()
    time = np.arange(len(signal)) / 8000
    signal += .15*np.sin(2*np.pi*180*time) * ((time > 3) & (time < 5))
    assert not ringback_samples(signal)


def test_decode_failure_is_unknown(tmp_path):
    assert not has_ringback(tmp_path/'missing.wav')
