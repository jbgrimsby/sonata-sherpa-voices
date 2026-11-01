"""Supra adapter: reuse caller's chunker, split actual phonemes.

Input is already prepared by Sonata's root text processing.
"""
from contextlib import contextmanager
import threading
import time

import numpy as np
import onnxruntime as ort

from .runtime import SupraONNX
from .fast_g2p import fallback_model
from . import frontend
from .g2p import english, oov


class Cancelled(Exception):
    pass


def split_ids(ids, limit=207):
    """Conserve every body ID, prefer word/clause boundaries, add BOS/EOS."""
    ids = list(ids)
    if limit < 3 or ids[:1] != [1] or ids[-1:] != [2] or any(i in (0, 1, 2) for i in ids[1:-1]):
        raise ValueError('Expected one framed phoneme sequence')
    body = ids[1:-1]
    budget = limit - 2
    while len(body) > budget:
        # Prefer a clause boundary in the latter half, then the last space.
        punctuation = [i + 1 for i, value in enumerate(body[:budget]) if value in (4, 8, 9, 10, 11, 12, 59)]
        spaces = [i + 1 for i, value in enumerate(body[:budget]) if value == 3]
        strong = [cut for cut in punctuation if cut >= budget // 2]
        cut = strong[-1] if strong else spaces[-1] if spaces else budget
        yield [1, *body[:cut], 2]
        body = body[cut:]
    if body:
        yield [1, *body, 2]


class BoundedSupra(SupraONNX):
    def __init__(self, directory, config, data, threads=2):
        super().__init__(directory, config, threads=threads)
        self._cancel = lambda: False
        self._deadline = None
        self._options = None
        self._lock = threading.Lock()
        self.english, self.frontend = english, frontend
        self.fallback = fallback_model(oov, self._check, data/'oov_bart_en_us.npz')
        self.g2p = english.EnglishG2P(fallback=english._NeuralFallback(self.fallback),
                                    lexicon=english.Lexicon(data/'us_gold.json', data/'us_silver.json'))

    def _check(self):
        if self._cancel():
            raise Cancelled()
        if self._deadline is not None and time.monotonic() >= self._deadline:
            raise TimeoutError('Supra pronunciation time budget exceeded; no text was discarded')

    def run(self, name, **inputs):
        self._check()
        try:
            result = self.sessions[name].run(None, inputs, self._options)[0]
        except Exception:
            self._check()
            raise
        self._check()
        return result

    @contextmanager
    def request(self, cancel_check):
        with self._lock:
            self._cancel = cancel_check or (lambda: False)
            self._options = ort.RunOptions()
            finished = threading.Event()
            def watch():
                while not finished.wait(.005):
                    if self._cancel():
                        self._options.terminate = True
                        return
            watcher = threading.Thread(target=watch, name='SupraCancel', daemon=True)
            watcher.start()
            try:
                self._check()
                yield
            finally:
                finished.set()
                watcher.join()
                self._deadline = None
                self._options = None
                self._cancel = lambda: False

    def phoneme_ids(self, prepared_text, *, seconds=2):
        """One G2P pass before token counting, without upstream 510-ID slicing."""
        self._check()
        self._deadline = time.monotonic() + seconds
        try:
            _, tokens = self.g2p(prepared_text)
            self._check()
            # Keep context from the whole bounded input; do not re-phonemize
            # each small acoustic piece or silently truncate a long token.
            symbols = self.english._tokens_to_ps(tokens)
            ids, dropped = self.frontend.phonemes_to_token_ids(symbols, max_tokens=len(symbols) + 2)
            if dropped:
                raise ValueError('Unsupported phonemes require explicit handling: ' + repr(dropped))
            return ids
        finally:
            self._deadline = None

    def _audio_blocks(self, ids):
        self._check()
        durs = self.durations(np.asarray(ids, np.int64))
        if int(durs.sum()) > 2400:
            if len(ids) <= 3:
                raise ValueError('One phoneme exceeds the audio frame budget')
            # Duration predictions are context dependent: split and recalculate,
            # never cut the mel/audio or assume a character count guarantees it.
            for part in split_ids(ids, limit=max(3, (len(ids) + 2) // 2)):
                yield from self._audio_blocks(part)
            return
        wav = self.synthesize_ids(ids)
        self._check()
        yield wav

    def stream(self, prepared_text, *, chunker, cancel_check=None, plan=None):
        """Yield PCM floats using Sonata's EXISTING text_chunks as admission.

        Additional boundaries are based on actual phonemes, not guessed letters.
        No per-block loudness normalization: caller controls utterance loudness.
        """
        try:
            with self.request(cancel_check):
                for text in chunker(prepared_text):
                    self._check()
                    if len(text) > 256:
                        raise ValueError('Caller chunker violated the existing 256-character contract')
                    ids = self.phoneme_ids(text)
                    for part in split_ids(ids):
                        self._check()
                        if plan is not None:
                            plan.append({'text': text, 'ids': part})
                        yield from self._audio_blocks(part)
        except Cancelled:
            return
