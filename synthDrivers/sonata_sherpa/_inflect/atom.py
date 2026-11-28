"""Inflect Atom waveform port; Apache-2.0 derivation, see credits."""
import numpy as np
from _aurora.runtime import rfft, irfft
from .control import checkpoint


def interpolate(values, positions, hop):
    values = np.asarray(values, dtype=np.float32)
    positions = positions.astype(np.float32) / np.float32(hop)
    left = np.minimum(np.floor(positions).astype(np.int64), len(values)-1)
    right = np.minimum(left+1, len(values)-1)
    alpha = positions-left.astype(np.float32)
    return values[left]*(1-alpha[:, None]) + values[right]*alpha[:, None]


def mel_interpolate(envelope, frequencies, sr):
    maximum = np.float32(2595.*np.log10(1.+(sr/2.)/700.))
    position = (np.float32(2595)*np.log10(1+np.maximum(frequencies, 0)/np.float32(700))
                / maximum * np.float32(envelope.shape[-1]-1))
    position = np.clip(position, 0, envelope.shape[-1]-1)
    left = np.floor(position).astype(np.int64)
    right = np.minimum(left+1, envelope.shape[-1]-1)
    alpha = position-left.astype(np.float32)
    return (np.take_along_axis(envelope, left, axis=-1)*(1-alpha)
            + np.take_along_axis(envelope, right, axis=-1)*alpha)


def waveform(features, params, noise):
    """Batch-one Atom DSP with caller-supplied noise for reference comparison."""
    f0, voiced, harmonic, noise_log = [np.asarray(features[k][0], dtype=np.float32)
        for k in ('f0_norm', 'voiced_logits', 'harmonic_log', 'noise_log')]
    count = len(f0)
    if not 2 <= count <= 4096 or int(features['frame_lengths'][0]) != count:
        raise ValueError('Only bounded, unpadded batch-one frames are supported')
    hop, sr, nfft = [int(params[k]) for k in ('hop_length', 'sample_rate', 'n_fft')]
    samples = count*hop
    noise = np.asarray(noise, dtype=np.float32)
    if noise.shape != (samples,) or not np.isfinite(noise).all():
        raise ValueError('Supply finite noise of exactly the waveform length')
    speaker = int(features['speaker_ids'][0])
    fundamental = np.clip(np.exp(interpolate(f0[:, None], np.arange(samples), hop)[:, 0]
        * params['f0_std'][speaker] + params['f0_mean'][speaker]), 20., sr*.45)
    # Match Torch cumsum's accumulation before output casting, including its
    # float32 boundary below 32768 samples. Atom phase starts BEFORE sample zero.
    frequency = fundamental.astype(np.float64 if samples > 32768 else np.float32)
    cumulative = np.cumsum(frequency, dtype=np.float64).astype(frequency.dtype)
    phase = np.remainder((cumulative-frequency)*np.asarray(2*np.pi/sr, dtype=frequency.dtype),
                         np.asarray(2*np.pi, dtype=frequency.dtype)).astype(np.float32)
    output = np.zeros(samples, dtype=np.float32)
    orders = np.arange(1, 81, dtype=np.float32)
    for start in range(0, samples, 4096):
        checkpoint()
        end = min(samples, start+4096)
        positions = np.arange(start, end)
        logs = np.clip(interpolate(harmonic, positions, hop), -12, 6)
        frequencies = fundamental[start:end, None]*orders
        gain = np.exp(mel_interpolate(logs, frequencies, sr))
        gain *= frequencies <= np.float32(.95*sr/2)
        angles = phase[start:end, None]*orders+params['theta']
        voice = interpolate(voiced[:, None], positions, hop)[:, 0]
        voice = 1/(1+np.exp(-voice))
        output[start:end] = np.sum(np.sin(angles)*gain, axis=-1)*voice
    padded = np.pad(noise, (nfft//2, nfft//2), mode='reflect')
    frames = np.lib.stride_tricks.sliding_window_view(padded, nfft)[::hop]
    window = (.5-.5*np.cos(2*np.pi*np.arange(nfft, dtype=np.float64)/nfft)).astype(np.float32)
    spectrum = rfft(frames*window, axis=-1)
    envelope = np.clip(np.concatenate((noise_log, noise_log[-1:]), axis=0), -12, 6)
    frequencies = np.broadcast_to(np.fft.rfftfreq(nfft, 1/sr).astype(np.float32),
                                 (len(envelope), nfft//2+1))
    gain = np.exp(mel_interpolate(envelope, frequencies, sr))
    filtered = irfft(spectrum*gain, n=nfft, axis=-1)*window
    out = np.zeros(samples+nfft, dtype=np.float32)
    norm = np.zeros_like(out)
    for index, frame in enumerate(filtered):
        if index % 32 == 0: checkpoint()
        offset = index*hop
        out[offset:offset+nfft] += frame
        norm[offset:offset+nfft] += window*window
    center = slice(nfft//2, nfft//2+samples)
    output += out[center]/norm[center]
    # Same zero-padded cross-correlation as Torch, without Aurora's final clip.
    return np.convolve(output, params['fir'][::-1], mode='same').astype(np.float32)
