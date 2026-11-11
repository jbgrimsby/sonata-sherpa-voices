"""Ninada mobile iSTFTNet in Sonata's shared helper.

The native frontend and windowing recipe come from the pinned MIT Ninada
source (see _ninada/LICENSE.txt). No model fetching or conversion at runtime.
"""
import hashlib
import json
from pathlib import Path
import re
import threading
import unicodedata

import numpy as np
import onnxruntime as ort

from _ninada.studio_g2p import STUDIO_VOCABS, clean_studio_text
from text_boundaries import TextBoundaryError, safe_cut


LATENT = "/Mul_8_output_0"
LANGUAGES = frozenset("sa hi kn mr bn ta te ml gu pa or".split())
HOP = 256
WINDOW = 80
HALO = 12
SCALES = np.asarray([1.0, 0.40, 0.0], dtype=np.float32)
FADE = 0.5 * (1 - np.cos(np.pi * (np.arange(HOP, dtype=np.float32) + .5) / HOP))
BOUNDARY = re.compile(r"(?<=[.!?।॥…])\s+")


def text_plan(text, lang, cancelled):
    """Preflight all clauses; don't let the frontend drop unsupported text."""
    if len(text) > 16384:
        raise TextBoundaryError("Ninada input budget exceeded")
    spec = STUDIO_VOCABS[lang]
    vocab, blank = spec["char_to_id"], int(spec["blank_id"])
    plan = []
    for sentence in BOUNDARY.split(text):
        while sentence.strip():
            if cancelled():
                return []
            end = safe_cut(sentence, 220) if len(sentence) > 220 else len(sentence)
            clause, sentence = sentence[:end], sentence[end:].lstrip()
            # Don't use auto-language detection: Hindi, Marathi and Sanskrit
            # share Devanagari but require their selected checkpoint's IDs.
            if any(ch.isdecimal() or (ch.isalpha() and "LATIN" in unicodedata.name(ch, ""))
                   for ch in clause):
                raise TextBoundaryError("Ninada requires native text and expanded numbers")
            cleaned = clean_studio_text(clause, lang)
            if any(ch not in vocab and unicodedata.category(ch)[0] in "LMN" for ch in cleaned):
                raise TextBoundaryError("Ninada text contains unsupported characters")
            ids = [blank]
            for ch in cleaned:
                if ch in vocab:
                    ids.extend((vocab[ch], blank))
            if len(ids) > 1:
                plan.append((clause, np.asarray([ids], dtype=np.int64)))
    return plan


def windows(total):
    start = 0
    while start < total:
        remaining = total - start
        if start == 0:
            count = total if total <= WINDOW else 64
        elif remaining <= 68:
            count = remaining
        else:
            count = (remaining + 1) // 2 if remaining <= 96 else 56
        yield start, start + count
        start += count


def _dc_block(audio, state):
    # Keep filter state within a request, never across speech/cancellation.
    previous_input, previous_output = state
    for i, value in enumerate(audio.tolist()):
        previous_output = value - previous_input + .9965 * previous_output
        audio[i] = previous_output
        previous_input = value
    return previous_input, previous_output


def _verified(root, name, assets):
    path = root / name
    spec = assets[name]
    if path.stat().st_size != spec["size"]:
        raise ValueError("Ninada graph size mismatch: " + name)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != spec["sha256"]:
            raise ValueError("Ninada graph checksum mismatch: " + name)
    return path


class NinadaEngine:
    sample_rate = 24000

    def __init__(self, config_path):
        path = Path(config_path)
        config = json.loads(path.read_text(encoding="utf-8"))
        self.lang = config["language"].split("_")[0]
        if (config.get("pipeline") != "ninada_onnx" or self.lang not in LANGUAGES
                or config.get("model") != "encoder.onnx" or config.get("sample_rate") != self.sample_rate):
            raise ValueError("Unsupported Ninada voice configuration")
        assets = {a["path"]: a for a in config["ninada_files"]}
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.encoder = self.decoder = None
        try:
            self.encoder = ort.InferenceSession(str(_verified(path.parent, "encoder.onnx", assets)),
                sess_options=options, providers=["CPUExecutionProvider"])
            self.decoder = ort.InferenceSession(str(_verified(path.parent, "decoder.onnx", assets)),
                sess_options=options, providers=["CPUExecutionProvider"])
            if ({v.name:v.type for v in self.encoder.get_inputs()} !=
                    {"input_ids":"tensor(int64)", "scales":"tensor(float)"}
                    or {v.name:v.type for v in self.decoder.get_inputs()} != {LATENT:"tensor(float)"}
                    or {v.name for v in self.encoder.get_outputs()} != {LATENT, "durations"}
                    or {v.name for v in self.decoder.get_outputs()} != {"waveform"}):
                raise ValueError("Unsupported Ninada graph contract")
        except BaseException:
            self.close()
            raise

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError("Ninada has one fixed speaker per download")
        cancelled = cancel_check or (lambda: False)
        plan = text_plan(text, self.lang, cancelled)
        if not plan or cancelled():
            return
        options = ort.RunOptions()
        finished = threading.Event()

        def monitor():
            while not finished.wait(.01):
                if cancelled():
                    options.terminate = True
                    return

        watcher = threading.Thread(target=monitor, daemon=True, name="NinadaCancel")
        watcher.start()
        try:
            yield from self._stream(plan, cancelled, options)
        except Exception:
            if not cancelled():
                raise
        finally:
            finished.set()
            watcher.join()

    def _stream(self, plan, cancelled, options):
        buffer = np.empty((1, 192, WINDOW), dtype=np.float32)
        state = (0., 0.)
        for index, (clause, ids) in enumerate(plan):
            if cancelled():
                return
            z, = self.encoder.run([LATENT], {"input_ids":ids, "scales":SCALES}, options)
            if (z.ndim != 3 or z.shape[:2] != (1, 192) or not 1 <= z.shape[2] <= 8192
                    or not np.isfinite(z).all()):
                raise ValueError("Invalid Ninada encoder output")
            total = z.shape[2]
            previous = None
            for start, end in windows(total):
                if cancelled():
                    return
                left, right = min(start, HALO), min(total-end, HALO)
                size = end-start+left+right
                buffer[:, :, :size] = z[:, :, start-left:end+right]
                buffer[:, :, size:] = buffer[:, :, size-1:size]
                result, = self.decoder.run(["waveform"], {LATENT:buffer}, options)
                if cancelled():
                    return
                wave = np.asarray(result, dtype=np.float32).reshape(-1)
                if wave.size != WINDOW*HOP or not np.isfinite(wave).all():
                    raise ValueError("Invalid Ninada decoder output")
                begin, finish = left*HOP, (left+end-start)*HOP
                audio = wave[begin:finish].copy()
                if previous is not None:
                    audio[:HOP] = (1-FADE)*previous + FADE*audio[:HOP]
                elif start == 0:
                    audio[:192] *= .5 * (1-np.cos(np.linspace(0, np.pi, 192)))
                previous = wave[finish:finish+HOP].copy() if right else None
                if end == total:
                    audio[-HOP:] *= .5 * (1+np.cos(np.linspace(0, np.pi, HOP)))
                    pause = (.12 if index == len(plan)-1 else
                        .14 if re.search(r"(?:॥|।।|。\s*。|\.\s*\.)\s*$", clause) else .035)
                    audio = np.pad(audio, (0, round(pause*self.sample_rate)))
                state = _dc_block(audio, state)
                over = np.abs(audio) > .96
                audio[over] = np.sign(audio[over])*(.96+.03*np.tanh((np.abs(audio[over])-.96)/.04))
                taper = .5*(1-np.cos(np.pi*(np.arange(64, dtype=np.float32)+.5)/64))
                audio[:64] *= taper
                audio[-64:] *= taper[::-1]
                mean = float(np.mean(audio))
                if abs(mean) > 1e-6:
                    audio -= mean*(1-np.cos(2*np.pi*(np.arange(len(audio), dtype=np.float32)+.5)/len(audio)))
                if not cancelled():
                    yield (np.clip(audio, -1, 1)*32767).astype("<i2").tobytes()

    def close(self):
        self.encoder = self.decoder = None
