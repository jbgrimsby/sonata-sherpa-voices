"""Isolated Aurora ONNX/NumPy prototype; no torch/transformers inference imports.

Derived from AuroraAI-Research/AuroraTTS-100K (Apache-2.0), pinned source and
notices recorded by convert_aurora_onnx.py. Batch-one, unpadded inference only.
Sonata inference uses a pinned compact frontend and bounded driver chunks.
"""
import json
from pathlib import Path

import numpy as np
import onnxruntime as ort
def rfft(value, axis=-1, workers=1):
    return np.fft.rfft(value, axis=axis).astype(np.complex64)


def irfft(value, n, axis=-1, workers=1):
    return np.fft.irfft(value, n=n, axis=axis).astype(np.float32)


class AuroraOnnx:
    def __init__(self, directory):
        directory = Path(directory)
        self.meta = json.loads((directory / "bundle.json").read_text(encoding="utf-8"))
        self.c = self.meta["config"]
        with np.load(directory / "dsp.npz", allow_pickle=False) as data:
            self.dsp = {key: data[key] for key in data.files}
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.encoder = ort.InferenceSession(str(directory / "encoder.onnx"), options,
                                            providers=["CPUExecutionProvider"])
        self.decoder = ort.InferenceSession(str(directory / "decoder.onnx"), options,
                                            providers=["CPUExecutionProvider"])
        self.g2p = None

    def init_frontend(self):
        # Existing NLTK resources must be provided through NLTK_DATA. Do not run
        # the upstream get_g2p, which imports torch and tries network downloads.
        from g2p_en import G2p
        self.g2p = G2p()

    def tokenize(self, text):
        if self.g2p is None:
            self.init_frontend()
        symbols = self.meta["symbols"]
        mapping = {symbol: index for index, symbol in enumerate(symbols)}
        sil, space = mapping["<sil>"], mapping[" "]
        ids = [sil]
        for token in self.g2p(text):
            token = self.meta["punct_map"].get(token, token)
            if token in mapping and token not in ("<pad>", "<sil>"):
                if token == " " and ids[-1] in (sil, space):
                    continue
                ids.append(mapping[token])
        while ids[-1] == space:
            ids.pop()
        ids.append(sil)
        return np.asarray([ids], dtype=np.int64)

    def acoustic(self, ids, speed=1.0, pitch_shift=0.0):
        if ids.ndim != 2 or ids.shape[0] != 1 or np.any(ids == 0):
            raise ValueError("Only batch-one unpadded token sequences are supported")
        if not np.isfinite(speed) or speed <= 0 or not np.isfinite(pitch_shift):
            raise ValueError("Invalid speed/pitch")
        x, mask, logd = self.encoder.run(None, {"ids": ids})
        dur = np.maximum(np.rint((np.exp(logd) - 1) / speed), 1).astype(np.float32)
        frames = int(dur.sum())
        if frames < 2 or frames > 20000:
            raise ValueError("Unsafe assessment utterance length")
        f0n, vuv, logah, logan = self.decoder.run(None, {
            "x": x, "mask": mask, "dur": dur,
            "frame_positions": np.arange(frames, dtype=np.float32) + np.float32(.5)})
        f0 = np.clip(np.exp(f0n * self.c["f0_std"] + self.c["f0_mean"] + pitch_shift), 60, 600)
        # sigmoid(vuv)>0.5 is equivalent to vuv>0, without overflow.
        return (f0, (vuv > 0).astype(np.float32), logah, logan), dur

    def waveform(self, acoustic, noise=None):
        """Match upstream centered STFT/ISTFT and FIR with bounded harmonics.

        Render bounded sample blocks: avoid upstream's 80 x full-audio amplitude
        and sinusoid matrices. Explicit supplied noise permits reference checks.
        """
        f0, voiced, logah, logan = [np.asarray(value[0], dtype=np.float32) for value in acoustic]
        c = self.c
        hop, nfft = c["hop"], c["n_fft"]
        length = (len(f0) - 1) * hop
        if length <= nfft // 2:
            raise ValueError("Too short for upstream reflect-centered STFT")
        j = np.arange(length) // hop
        fraction = (np.arange(length) % hop).astype(np.float32) / hop

        def interpolate(values):
            return values[j] * (1 - fraction) + values[j + 1] * fraction

        f0s = interpolate(f0)
        if length > 32768:
            phase = np.remainder(np.cumsum(f0s.astype(np.float64) * (2 * np.pi / c["sr"])), 2 * np.pi).astype(np.float32)
        else:
            increments = f0s * np.float32(2 * np.pi / c["sr"])
            phase = np.remainder(np.cumsum(increments, dtype=np.float64).astype(np.float32), np.float32(2 * np.pi))
        harmonic = np.zeros(length, dtype=np.float32)
        rows = np.arange(len(f0))
        harmonics = np.arange(1, c["n_harm"] + 1, dtype=np.float32)
        freqs = f0[:, None] * harmonics
        pos = np.clip(2595 * np.log10(1 + freqs / 700) / self.dsp["nyq_mel"], 0, 1) * (c["kh"] - 1)
        lower = np.minimum(np.floor(pos).astype(np.int64), c["kh"] - 2)
        fr = pos - lower.astype(np.float32)
        envelope = logah[rows[:, None], lower] * (1 - fr) + logah[rows[:, None], lower + 1] * fr
        amp = np.exp(envelope) * (freqs < .95 * c["sr"] / 2) * voiced[:, None]
        for start in range(0, length, 4096):
            end = min(start + 4096, length)
            index = j[start:end]
            part = fraction[start:end, None]
            amplitudes = amp[index] * (1 - part) + amp[index + 1] * part
            angles = phase[start:end, None] * harmonics + self.dsp["theta"]
            harmonic[start:end] = np.sum(amplitudes * np.sin(angles), axis=1)
        if noise is None:
            noise = np.random.default_rng().standard_normal(length, dtype=np.float32)
        noise = np.asarray(noise, dtype=np.float32).reshape(-1)
        if len(noise) != length:
            raise ValueError("Noise length must match waveform")
        padded = np.pad(noise, (nfft // 2, nfft // 2), mode="reflect")
        frames = np.lib.stride_tricks.sliding_window_view(padded, nfft)[::hop]
        window = self.dsp["window"]
        spectrum = rfft(frames * window, axis=-1, workers=1)
        magnitude = np.exp(logan @ self.dsp["interp"])
        filtered = irfft(spectrum * magnitude, n=nfft, axis=-1, workers=1) * window
        out = np.zeros(length + nfft, dtype=np.float32)
        norm = np.zeros_like(out)
        square = window * window
        for index, frame in enumerate(filtered):
            start = index * hop
            out[start:start + nfft] += frame
            norm[start:start + nfft] += square
        center = slice(nfft // 2, nfft // 2 + length)
        shaped_noise = out[center] / norm[center]
        # torch conv1d is cross-correlation, not mathematical convolution.
        wave = np.convolve(harmonic + shaped_noise, self.dsp["fir"][::-1], mode="same")
        return np.clip(wave, -1, 1).astype(np.float32)

    def synthesize(self, text):
        acoustic, _ = self.acoustic(self.tokenize(text))
        return self.waveform(acoustic), self.c["sr"]
