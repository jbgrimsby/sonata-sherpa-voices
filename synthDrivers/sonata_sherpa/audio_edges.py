"""Model-opt-in PCM edge cleanup. Never trim internal pauses or NVDA breaks."""
import numpy as np


def trim_quiet_tail(pcm, sample_rate, *, threshold=58, fade_ms=10):
    if not pcm:
        return pcm
    if sample_rate <= 0 or threshold < 0 or fade_ms < 0 or len(pcm) % 2:
        raise ValueError('Invalid quiet-tail PCM contract')
    samples = np.frombuffer(pcm, dtype='<i2')
    active = np.flatnonzero(np.abs(samples.astype(np.int32)) > threshold)
    if not active.size:
        return pcm
    samples = samples[:int(active[-1])+1].copy()
    fade = min(samples.size, int(sample_rate*fade_ms/1000))
    if fade:
        samples[-fade:] = (samples[-fade:].astype(np.float64)
                          * np.linspace(1., 0., fade, endpoint=True)).astype('<i2')
    return samples.tobytes()
