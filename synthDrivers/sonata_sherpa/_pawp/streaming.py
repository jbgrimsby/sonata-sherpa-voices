"""PAWP Apache-2.0 NumPy streaming functions, pinned 4c61307e.
Only these three inference functions extracted; Torch/export code excluded.
See LICENSE/NOTICE; inference algorithms unchanged.
"""
from __future__ import annotations
from typing import cast
import numpy as np

def hann_istft_numpy(
    real_spec: np.ndarray,
    imag_spec: np.ndarray,
    n_fft: int = 1024,
    hop_length: int = 240,
    window: np.ndarray | None = None,
) -> np.ndarray:
    """
    Fast NumPy vectorized inverse STFT matching `torch.istft(..., center=True)`.
    Expects `(n_bins, T_frames)` real and imaginary arrays.
    """
    if window is None:
        window = np.hanning(n_fft + 1)[:-1].astype(np.float32)

    n_frames = real_spec.shape[1]
    if n_frames <= 0:
        return np.zeros(0, dtype=np.float32)

    complex_spec = real_spec.astype(np.float32) + 1j * imag_spec.astype(np.float32)
    frames = np.fft.irfft(complex_spec, n=n_fft, axis=0).astype(np.float32)
    frames *= window[:, None]

    raw_len = (n_frames - 1) * hop_length + n_fft
    audio = np.zeros(raw_len, dtype=np.float32)
    win_env = np.zeros(raw_len, dtype=np.float32)
    win_sq = window * window

    for t in range(n_frames):
        offset = t * hop_length
        audio[offset : offset + n_fft] += frames[:, t]
        win_env[offset : offset + n_fft] += win_sq

    nonzero = win_env > 1e-8
    audio[nonzero] /= win_env[nonzero]
    pad = n_fft // 2
    if raw_len <= 2 * pad:
        return np.zeros(0, dtype=np.float32)
    return audio[pad : raw_len - pad].astype(np.float32)


def _expand_frames_numpy(
    enc_h: np.ndarray,
    durations: np.ndarray,
    prog_weight: np.ndarray,
    prog_bias: np.ndarray,
) -> np.ndarray:
    """Vectorized NumPy length regulation for ultra-low CPU overhead."""
    int_durs = np.maximum(np.round(durations[0]).astype(np.int64), 1)
    expanded = np.repeat(enc_h[0], int_durs, axis=0)
    prog_chunks = []
    for d in int_durs:
        steps = np.arange(d, dtype=np.float32)
        denom = float(max(d, 1))
        prog_chunks.append(np.stack([steps / denom, (d - 1 - steps) / denom], axis=-1))
    prog = np.concatenate(prog_chunks, axis=0)
    return cast(np.ndarray, (expanded + (prog @ prog_weight.T + prog_bias))[None, :, :])


def _stream_frame_windows(
    total_frames: int,
    first_chunk_frames: int,
    chunk_frames: int,
    left_halo: int,
    right_halo: int,
    n_fft: int,
    hop_length: int,
    window: np.ndarray,
    decode_window_fn: object,
) -> Iterator[np.ndarray]:
    """Slice bounded receptive-field windows and yield clean overlap-free PCM chunks."""
    from collections.abc import Callable

    decode_cb = cast(Callable[[int, int], tuple[np.ndarray, np.ndarray]], decode_window_fn)
    cursor = 0
    step = 0
    while cursor < total_frames:
        cur_size = first_chunk_frames if step == 0 else chunk_frames
        end = min(cursor + cur_size, total_frames)
        w_start = max(0, cursor - left_halo)
        w_end = min(total_frames, end + right_halo)

        real_win, imag_win = decode_cb(w_start, w_end)
        # Keep tiny iSTFT context frame overlap (2 frames on each side) to eliminate edge ripple
        spec_pad_l = min(2, cursor - w_start)
        spec_pad_r = min(2, w_end - end)
        rel_l = cursor - w_start
        rel_r = end - w_start

        sub_real = real_win[:, rel_l - spec_pad_l : rel_r + spec_pad_r]
        sub_imag = imag_win[:, rel_l - spec_pad_l : rel_r + spec_pad_r]
        audio_win = hann_istft_numpy(
            sub_real, sub_imag, n_fft=n_fft, hop_length=hop_length, window=window
        )

        trim_l = spec_pad_l * hop_length
        target_samples = (
            (end - cursor) * hop_length
            if end < total_frames
            else max((end - cursor - 1) * hop_length, 0)
        )
        if len(audio_win) >= trim_l + target_samples and target_samples > 0:
            yield audio_win[trim_l : trim_l + target_samples]
        elif len(audio_win) > trim_l:
            yield audio_win[trim_l:]
        cursor = end
        step += 1
