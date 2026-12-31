"""Kitsune's fixed PT-BR graph; existing IPA leases and root number preparation.

Symbol order/comma-padding contract adapted from Heitorkk2/Kitsune-TTS,
GPL-3.0-only. See libs/sonata_licenses/kitsune-NOTICE.txt. No upstream installer,
Torch, independent eSpeak lifetime, or second number-normalization layer.
"""
import hashlib
import json
from pathlib import Path
import re
import threading
import time
import unicodedata

import numpy as np
import onnxruntime as ort
from ipa_frontend import IPAFrontend
from sonata_kitsune import REVISION, ASSETS, SPEAKERS, SYMBOLS
from text_boundaries import TextBoundaryError, safe_cut

_IDS = {symbol: index for index, symbol in enumerate(SYMBOLS)}
_TOKEN_LIMIT = 1200
_SENTENCE_BREAK = re.compile(r'(?<=[.!?…])\s+')
_SPACE = re.compile(r'\s')


class _TokenBudgetExceeded(TextBoundaryError):
    """The complete text needs more than one Kitsune graph call."""


def sequence(frontend, text):
    # Root driver processing owns numbers, symbols and character names. Match
    # the upstream case/NFC/space/comma contract for already-prepared text.
    text = ' '.join(str(text).lower().split())
    if not text or not any(ch.isalnum() for ch in text):
        return []
    if len(text) > 8192:
        raise ValueError('Kitsune text budget exceeded')
    if not text.startswith(','):
        text = ', ' + text
    if not text.endswith(','):
        text += ' ,'
    phones = unicodedata.normalize('NFC', ' '.join(frontend(text).split()))
    # As upstream cleaned_text_to_sequence, unsupported formatting/tie marks
    # have no graph ID. Never silently drop an unknown actual speech sound.
    unknown = {ch for ch in phones if ch not in _IDS and
               ch not in ('\u0361', '\u035c', '\u200d') and
               not unicodedata.category(ch).startswith(('P', 'C'))}
    if unknown:
        raise ValueError('Kitsune received unsupported speech sounds')
    ids = [_IDS[ch] for ch in phones if ch in _IDS]
    if not ids:
        raise ValueError('Kitsune token budget exceeded')
    if len(ids) > _TOKEN_LIMIT:
        raise _TokenBudgetExceeded('Kitsune token budget exceeded')
    return ids


def _split_for_tokens(text):
    midpoint = len(text) // 2
    if midpoint == 0:
        raise _TokenBudgetExceeded('Kitsune token budget exceeded')
    # Prefer a sentence near the middle. Keep a single long first word
    # intact when its first usable boundary lies after the midpoint.
    sentences = _SENTENCE_BREAK.finditer(text, midpoint // 2, midpoint + midpoint // 2)
    sentence = min(sentences, key=lambda m: abs(m.start() - midpoint), default=None)
    if sentence is not None:
        return safe_cut(text, sentence.start())
    try:
        return safe_cut(text, midpoint)
    except TextBoundaryError:
        next_space = _SPACE.search(text, midpoint)
        if next_space is None:
            raise
        return safe_cut(text, next_space.start())


def _token_batches(frontend, text, stopped):
    """Preflight all batches before PCM so an unsplittable unit can recover."""
    batches = []
    pending = [text]
    while pending:
        if stopped():
            return []
        part = pending.pop()
        try:
            ids = sequence(frontend, part)
        except _TokenBudgetExceeded:
            cut = _split_for_tokens(part)
            pending.extend((part[cut:], part[:cut]))
            continue
        if ids:
            batches.append(ids)
    return batches


class KitsuneEngine:
    sample_rate = 22050

    def __init__(self, config_path, espeak_data_parent=None):
        self.frontend = self.session = None
        path = Path(config_path).resolve()
        config = json.loads(path.read_text('utf8'))
        if config.get('pipeline') != 'kitsune_onnx' or config.get('model_revision') != REVISION:
            raise ValueError('Unknown Kitsune profile revision')
        for key, expected in (('model', 'kitsune39M.onnx'), ('model_config', 'model_config.json')):
            if config.get(key) != expected:
                raise ValueError('Unexpected Kitsune asset path')
        model = path.parent/config['model']
        metadata = path.parent/config['model_config']
        if not model.resolve().is_relative_to(path.parent) or not metadata.resolve().is_relative_to(path.parent):
            raise ValueError('Kitsune asset escapes model directory')
        expected = ASSETS['model_config.json']
        if metadata.stat().st_size != expected[1] or hashlib.sha256(metadata.read_bytes()).hexdigest() != expected[2]:
            raise ValueError('Kitsune configuration checksum mismatch')
        upstream = json.loads(metadata.read_text('utf8'))
        if upstream['data']['sampling_rate'] != self.sample_rate or upstream['speakers'] != {name.lower(): i for i, name in enumerate(SPEAKERS)}:
            raise ValueError('Kitsune speaker/audio contract mismatch')
        try:
            parent = Path(espeak_data_parent) if espeak_data_parent else None
            self.frontend = IPAFrontend(parent/'espeak.dll' if parent else None, parent, 'pt-br')
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            self.session = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
            expected_inputs = [('x', 'tensor(int64)'), ('x_lengths', 'tensor(int64)'),
                               ('sid', 'tensor(int64)'), ('noise_scale', 'tensor(float)'),
                               ('length_scale', 'tensor(float)')]
            if [(v.name, v.type) for v in self.session.get_inputs()] != expected_inputs:
                raise ValueError('Kitsune ONNX input contract mismatch')
            if [(v.name, v.type) for v in self.session.get_outputs()] != [('audio', 'tensor(float)')]:
                raise ValueError('Kitsune ONNX output contract mismatch')
        except BaseException:
            self.close()
            raise

    def stream(self, text, cancel_check=None, speaker=None):
        stopped = cancel_check or (lambda: False)
        if stopped():
            return
        speaker = 1 if speaker is None else int(speaker)
        if speaker not in range(5):
            raise ValueError('Unknown Kitsune speaker')
        for ids in _token_batches(self.frontend, str(text), stopped):
            if stopped():
                return
            yield from self._stream_batch(ids, stopped, speaker)

    def _stream_batch(self, ids, stopped, speaker):
        feed = dict(x=np.array([ids], np.int64), x_lengths=np.array([len(ids)], np.int64),
                    sid=np.array([speaker], np.int64), noise_scale=np.array([.667], np.float32),
                    length_scale=np.array([1.], np.float32))
        options = ort.RunOptions()
        finished = threading.Event()
        timed_out = threading.Event()
        deadline = time.monotonic() + 25
        def watch():
            while not finished.wait(.01):
                if stopped() or time.monotonic() >= deadline:
                    if not stopped():
                        timed_out.set()
                    options.terminate = True
                    return
        monitor = threading.Thread(target=watch, name='Kitsune-inference-bound', daemon=True)
        monitor.start()
        try:
            try:
                outputs = self.session.run(['audio'], feed, options)
            except Exception:
                if stopped():
                    return
                if timed_out.is_set():
                    raise TimeoutError('Kitsune inference budget exceeded') from None
                raise
        finally:
            finished.set()
            monitor.join(timeout=.1)
        if stopped():
            return
        if timed_out.is_set():
            raise TimeoutError('Kitsune inference budget exceeded')
        audio = np.asarray(outputs[0], np.float32)
        if audio.ndim != 3 or audio.shape[:2] != (1, 1):
            raise ValueError('Kitsune output shape mismatch')
        samples = audio[0, 0]
        if not len(samples) or len(samples) > self.sample_rate*60 or not np.isfinite(samples).all():
            raise ValueError('Invalid or beyond-bound Kitsune audio')
        yield (np.clip(samples, -1., 1.)*32767).astype('<i2').tobytes()

    def close(self):
        self.session = None
        if self.frontend is not None:
            self.frontend.close()
            self.frontend = None
