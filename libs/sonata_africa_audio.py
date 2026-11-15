"""Bounded African reference preparation, adapted from AfriSpeech's MIT code.

Copyright (c) 2026 AfriSpeech / Ghana NLP; Copyright (c) Kyutai.
Upstream b75018b1802d5d10901ed460392aaddfcd604775, africa_tts/tts.py.
Full notice: sonata_licenses/africa-tts-MIT.txt. No model or NVDA imports.
"""


def trim_silence(audio, sample_rate):
    """Keep natural decays plus180ms padding; never invent sound or alter input."""
    import numpy as np
    value = np.asarray(audio, dtype=np.float32)
    if value.ndim != 1 or not np.isfinite(value).all():
        raise ValueError('Invalid African voice reference audio')
    if type(sample_rate) is not int or not 8000 <= sample_rate <= 192000:
        raise ValueError('Invalid African voice reference sample rate')
    frame = int(.02 * sample_rate)
    count = len(value) // frame
    if not count:
        return value
    rms = np.sqrt(np.mean(value[:count*frame].reshape(count, frame)**2, axis=1))
    voiced = np.flatnonzero(rms > max(float(rms.max())*.02, .002))
    if not len(voiced):
        return value  # All-silent/very quiet inputs retain the existing policy.
    pad = int(.18*sample_rate)
    start = max(0, int(voiced[0])*frame-pad)
    end = min(len(value), (int(voiced[-1])+1)*frame+pad)
    minimum = int(1.2*sample_rate)
    if end-start < minimum:
        end = min(len(value), end+minimum-(end-start))
        start = max(0, min(start, end-minimum))
    if start == 0 and end == len(value):
        return value
    result = value[start:end].copy()
    fade = int(.015*sample_rate)
    if len(result) > 2*fade:
        ramp = np.linspace(0., 1., fade, dtype=np.float32)
        if start:
            result[:fade] *= ramp
        if end < len(value):
            result[-fade:] *= ramp[::-1]
    return result
