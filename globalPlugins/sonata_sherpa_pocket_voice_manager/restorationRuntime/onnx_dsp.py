"""Torch-free Resemble DSP, validated against the original MIT inference.

Sonata integration GPL-3.0-or-later; Resemble AI architecture MIT.
Sinc/Kaiser resampling formulation: Torchaudio BSD-2-Clause, see included notice.
"""
import math
import numpy as np
import scipy.fft as fft
import scipy.signal as signal
from scipy.special import expit
import onnxruntime as ort

def session(path):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    options.enable_mem_pattern = False
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])

def stft(wav, n_fft=1680, hop=420, reflect=True, drop_last=True):
    padded = np.pad(wav, (n_fft // 2, n_fft // 2), mode="reflect" if reflect else "constant")
    frames = np.lib.stride_tricks.sliding_window_view(padded, n_fft)[::hop]
    if drop_last:
        frames = frames[:-1]
    window = signal.windows.hann(n_fft, sym=False).astype(np.float32)
    return fft.rfft(frames * window, axis=-1).T

def istft(spectrum, n_fft=1680, hop=420):
    spectrum = np.pad(spectrum, ((0, 0), (0, 1)), mode="edge")
    frames = fft.irfft(spectrum.T, n=n_fft, axis=-1)
    window = signal.windows.hann(n_fft, sym=False).astype(np.float32)
    size = n_fft + hop * (len(frames) - 1)
    output, envelope = np.zeros(size, np.float64), np.zeros(size, np.float64)
    for index, frame in enumerate(frames):
        start = index * hop
        output[start:start + n_fft] += frame * window
        envelope[start:start + n_fft] += window ** 2
    sl = slice(n_fft // 2, size - n_fft // 2)
    return np.divide(output[sl], envelope[sl], out=np.zeros_like(output[sl]), where=envelope[sl] > 1e-11).astype(np.float32)

def mel_filters(n_fft=2048, sr=44100, n_mels=128):
    def to_mel(hz):
        hz = np.asarray(hz, dtype=np.float64)
        linear = hz / (200. / 3)
        return np.where(hz >= 1000, 15 + np.log(np.maximum(hz, 1e-30) / 1000) / (np.log(6.4) / 27), linear)
    values = np.linspace(to_mel(0), to_mel(sr // 2), n_mels + 2)
    hz = np.where(values >= 15, 1000 * np.exp((values - 15) * (np.log(6.4) / 27)), values * (200. / 3))
    freqs = np.linspace(0, sr // 2, n_fft // 2 + 1)
    rising = (freqs[None, :] - hz[:-2, None]) / (hz[1:-1] - hz[:-2])[:, None]
    falling = (hz[2:, None] - freqs[None, :]) / (hz[2:] - hz[1:-1])[:, None]
    return (np.maximum(0, np.minimum(rising, falling)) * (2 / (hz[2:] - hz[:-2]))[:, None]).astype(np.float32)

FILTERS = mel_filters()
MEAN = np.float32(.3232421875)
STD = np.float32(np.sqrt(.03741455078125 + 1e-9))


def mel(wav):
    wav = np.asarray(wav, np.float32)
    emphasized = wav - np.float32(.97) * np.pad(wav[:-1], (1, 0))
    magnitude = np.abs(stft(emphasized, 2048, 420, reflect=False, drop_last=False))
    magnitude = FILTERS @ magnitude
    return ((20 * np.log10(np.maximum(magnitude, np.float32(1e-4))) + 80) / 95).astype(np.float32)[..., :-1]

def denoise_segment(wav, model):
    x = wav / (np.max(np.abs(wav)) + np.float32(1e-7))
    spectrum = stft(x)
    mag = np.abs(spectrum)
    cos = np.divide(spectrum.real, mag, out=np.ones_like(mag), where=mag > 0)
    sin = np.divide(spectrum.imag, mag, out=np.zeros_like(mag), where=mag > 0)
    output = model.run(None, {"stft3": np.stack([mag, cos, sin], axis=0)[None].astype(np.float32)})[0][0]
    mask = expit(output[0])
    real, imag = np.tanh(output[1]), np.tanh(output[2])
    norm = np.sqrt(real ** 2 + imag ** 2 + np.float32(1e-7))
    cr, si = real / norm, imag / norm
    separated = np.maximum(0, mag * mask) * ((cos * cr - sin * si) + 1j * (sin * cr + cos * si))
    return istft(separated)

def times(nfe=64):
    from scipy.optimize import brentq
    a = brentq(lambda x: sum(x ** n for n in range(1, 4)) - 1, 0, 1) ** 4
    raw = np.linspace(0, 1, nfe // 2 + 1)
    return (a ** raw - 1) / (a - 1)

def overlap_offset(previous, current, sample_rate=44100):
    """Resemble's mel-envelope overlap alignment, implemented without Torch."""
    hop = sample_rate // 200
    win = hop * 4
    n_fft = 2 ** (win - 1).bit_length()
    freqs = np.linspace(0, sample_rate // 2, n_fft // 2 + 1)
    points = 700 * (10 ** (np.linspace(0, 2595 * np.log10(1 + sample_rate / 2 / 700), 82) / 2595) - 1)
    up = (freqs[None, :] - points[:-2, None]) / (points[1:-1] - points[:-2])[:, None]
    down = (points[2:, None] - freqs[None, :]) / (points[2:] - points[1:-1])[:, None]
    bank = np.maximum(0, np.minimum(up, down)).astype(np.float32)
    window = np.pad(signal.windows.hann(win, sym=False), ((n_fft - win) // 2, (n_fft - win) // 2)).astype(np.float32)
    def features(x):
        x = np.pad(x, (n_fft // 2, n_fft // 2), mode="reflect")
        frames = np.lib.stride_tricks.sliding_window_view(x, n_fft)[::hop]
        spec = np.abs(fft.rfft(frames * window, axis=-1)).T ** 2
        return np.log1p(bank @ spec)
    a, b = features(previous), features(current)
    corr = np.abs(fft.ifft(fft.fft(a, axis=-1) * fft.fft(b, axis=-1).conj(), axis=-1)).mean(axis=0)
    index = int(np.argmax(corr))
    if index > len(corr) // 2:
        index -= len(corr)
    return -index * hop

def merge(chunks, length, hop, result_length):
    output = np.zeros((len(chunks) - 1) * hop + length, np.float32)
    overlap = length - hop
    incoming = np.r_[np.linspace(0, 1, overlap, dtype=np.float32), np.ones(hop, np.float32)]
    outgoing = np.r_[np.ones(hop, np.float32), np.linspace(1, 0, overlap, dtype=np.float32)]
    for index, chunk in enumerate(chunks):
        chunk = np.pad(chunk, (0, max(0, length - len(chunk))))[:length]
        start = index * hop
        if index:
            start -= overlap_offset(chunks[index - 1][-overlap:], chunk[:overlap])
        fade = outgoing if index == 0 else incoming if index == len(chunks) - 1 else incoming * outgoing
        lo, hi = max(0, start), min(len(output), start + length)
        output[lo:hi] += (chunk * fade)[lo - start:hi - start]
    return output[:result_length]

def feature_window_starts(frames, length=262, hop=192):
    """Right-align the final fixed vocoder window, not a fresh acoustic chunk."""
    if frames <= 0 or not 0 < hop < length:
        raise ValueError("Positive frames and overlapping windows required")
    if frames <= length:
        return [0]
    starts = list(range(0, frames - length + 1, hop))
    if starts[-1] != frames - length:
        starts.append(frames - length)
    return starts

def merge_feature_windows(chunks, starts, frames, length=262, samples_per_frame=420):
    """Blend on the shared feature/noise clock; do not realign speech twice."""
    if len(chunks) != len(starts) or not chunks or starts[0] != 0:
        raise ValueError("One chunk per ordered start, beginning at zero")
    size = frames * samples_per_frame
    output, weights = np.zeros(size, np.float64), np.zeros(size, np.float64)
    for i, (chunk, start) in enumerate(zip(chunks, starts)):
        wav = np.asarray(chunk, np.float32).flatten()
        if len(wav) != length * samples_per_frame:
            raise ValueError("Vocoder output must match its fixed feature window")
        fade = np.ones(len(wav), np.float64)
        if i:
            overlap = (starts[i - 1] + length - start) * samples_per_frame
            if overlap <= 0:
                raise ValueError("Feature windows must overlap")
            fade[:overlap] *= np.linspace(0, 1, overlap)
        if i + 1 < len(starts):
            overlap = (start + length - starts[i + 1]) * samples_per_frame
            fade[-overlap:] *= np.linspace(1, 0, overlap)
        lo, hi = start * samples_per_frame, min(size, (start + length) * samples_per_frame)
        output[lo:hi] += wav[:hi - lo] * fade[:hi - lo]
        weights[lo:hi] += fade[:hi - lo]
    if not np.all(weights > 0):
        raise ValueError("Uncovered feature-clock samples")
    return (output / weights).astype(np.float32)

def resample_audio(audio, original_rate, target_rate=44100):
    """Band-limited sinc interpolation, matching the installed Kaiser settings.

    Formula follows the installed Torchaudio reference. Blocked matrix products
    bound workspace rather than materializing a whole recording's filter views.
    """
    import numpy as np
    from scipy.special import i0
    if audio.ndim != 1 or not len(audio) or not np.isfinite(audio).all() or original_rate <= 0:
        raise ValueError("Nonempty finite mono audio and positive sample rate required")
    if original_rate == target_rate:
        return audio.astype(np.float32, copy=True)
    common = math.gcd(original_rate, target_rate)
    down, up = original_rate // common, target_rate // common
    base = min(down, up) * .9475937167399596
    width = math.ceil(64 * down / base)
    index = np.arange(-width, width + down, dtype=np.float64)[None] / down
    position = (np.arange(up, dtype=np.float64)[:, None] / -up + index) * base
    position = np.clip(position, -64, 64)
    beta = 14.769656459379492
    window = i0(beta * np.sqrt(np.maximum(0., 1 - (position / 64) ** 2))) / i0(beta)
    kernel = (np.sinc(position) * window * (base / down)).astype(np.float32)
    padded = np.pad(audio, (width, width + down))
    views = np.lib.stride_tricks.sliding_window_view(padded, kernel.shape[1])[::down]
    count = math.ceil(up * len(audio) / down)
    output = np.empty(len(views) * up, np.float32)
    for start in range(0, len(views), 4096):
        block = views[start:start + 4096] @ kernel.T
        output[start * up:(start + len(block)) * up] = block.reshape(-1)
    return output[:count]

