"""Conservative US ringback corroboration for an already empty ASR result.

This is not a speech detector. Only combine it with an empty transcription;
never use a tone match to override a transcript or classify arbitrary silence.
"""
import subprocess

import numpy as np


def ringback_samples(samples, sample_rate=8000):
    audio = np.asarray(samples, dtype=float)
    if audio.ndim != 1 or not 12 * sample_rate <= len(audio) <= 120 * sample_rate:
        return False
    size = sample_rate // 10
    frames = audio[:len(audio) // size * size].reshape(-1, size)
    power = abs(np.fft.rfft(frames * np.hanning(size), axis=1)) ** 2
    frequencies = np.fft.rfftfreq(size, 1 / sample_rate)
    total = power.sum()
    if not np.isfinite(total) or total <= 0:
        return False
    low = power[:, (frequencies >= 430) & (frequencies <= 450)].sum(axis=1)
    high = power[:, (frequencies >= 470) & (frequencies <= 490)].sum(axis=1)
    ring_band = power[:, (frequencies >= 420) & (frequencies <= 500)].sum(axis=1)
    if ring_band.sum() / total < .99:
        return False
    # Both tones must be present, with the characteristic two-second bursts
    # and four-second gaps. Reject busy signals, steady tones and short clips.
    energy = low + high
    active = energy > energy.max() * .15
    edges = np.diff(np.r_[False, active, False].astype(int))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    if len(starts) < 2 or np.any((ends - starts < 15) | (ends - starts > 25)):
        return False
    if np.any((np.diff(starts) < 55) | (np.diff(starts) > 65)):
        return False
    balance = low[active] / np.maximum(high[active], 1e-20)
    return bool(np.all((balance > .4) & (balance < 2.5)))


def has_ringback(path):
    """Analyze the full bounded recording locally; decoding failure is unknown."""
    try:
        result = subprocess.run(
            ['ffmpeg', '-v', 'error', '-i', str(path), '-t', '121',
             '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1'],
            capture_output=True, check=True, timeout=30,
        )
        return ringback_samples(np.frombuffer(result.stdout, dtype='<i2').astype(float) / 32768)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def ringing_only_result():
    return {
        'overall_status': 'NON_GRADABLE', 'grading_status': 'NON_GRADABLE',
        'qa_outcome': 'NOT_GRADABLE', 'is_gradable': False, 'score': None,
        'pass_rate_credit': None, 'criteria': [], 'review_required': False,
        'program': 'UNKNOWN', 'loan_type': 'UNKNOWN', 'model_name': None,
        'non_gradable_reason_code': 'CUSTOMER_NEVER_CONNECTED',
        'non_gradable_reason_detail': 'Ringing only; no conversation was transcribed. No AI grade was assigned.',
        'summary': 'Not gradable: ringing only, with no usable conversation.',
    }
