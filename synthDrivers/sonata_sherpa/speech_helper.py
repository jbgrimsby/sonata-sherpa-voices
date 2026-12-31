"""Persistent out-of-process model host for Sonata.

This file deliberately imports no NVDA modules.  It owns every neural model
and sends signed 16-bit mono PCM back to the NVDA-side client.
"""
import asyncio
from collections import OrderedDict
import importlib.util
import hashlib
import json
import os
import re
import sys
import threading
import time
import traceback
import unicodedata
import wave
from multiprocessing.connection import Listener
from pathlib import Path

BASE = Path(__file__).resolve().parent
POCKET_SPEAKER_CACHE_SIZE = 4
# Historical constant name;the accepted treatment is now the English default.
POCKET_OPENING_PRIVATE_BUILD = True
ADDON_ROOT = BASE.parents[1]
LIBS = ADDON_ROOT / "libs"
for path in (os.fspath(LIBS), os.fspath(BASE)):
    if path not in sys.path:
        sys.path.insert(0, path)
PHOONNX_RUNTIME = LIBS / "phoonnx_runtime"
if PHOONNX_RUNTIME.is_dir() and os.fspath(PHOONNX_RUNTIME) not in sys.path:
    sys.path.insert(0, os.fspath(PHOONNX_RUNTIME))

def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

sherpa = _load_module("sonata_helper_sherpa", BASE / "helper_sherpa_backend.py")
pocket_cpp_module = _load_module("sonata_helper_pocket_cpp", BASE / "pocket_cpp_engine.py")
pocket_rust_module = _load_module("sonata_helper_pocket_rust", BASE / "pocket_rust_engine.py")
pocket_legacy_module = _load_module(
    "sonata_helper_pocket_legacy",
    BASE / "pocket_native_legacy_engine.py",
)
tiny_module = _load_module("sonata_helper_tiny", BASE / "tiny_tts_engine.py")
optispeech_module = _load_module(
    "sonata_helper_optispeech",
    BASE / "optispeech_engine.py",
)
glowtts_module = _load_module(
    "sonata_helper_glowtts",
    BASE / "glowtts_engine.py",
)
fastpitch_module = _load_module(
    "sonata_helper_fastpitch",
    BASE / "fastpitch_engine.py",
)
matcha_fused_module = _load_module(
    "sonata_helper_matcha_fused",
    BASE / "matcha_fused_engine.py",
)
mixer_tts_module = _load_module(
    "sonata_helper_mixer_tts",
    BASE / "mixer_tts_engine.py",
)
nabra_module = _load_module(
    "sonata_helper_nabra",
    BASE / "nabra_onnx_engine.py",
)
kokoro_misaki_module = _load_module(
    "sonata_helper_kokoro_misaki",
    BASE / "kokoro_misaki_engine.py",
)
phoonnx_module = _load_module("sonata_helper_phoonnx", BASE / "phoonnx_engine.py")
sanotts_module = _load_module("sonata_helper_sanotts", BASE / "sanotts_engine.py")
ito_module = _load_module("sonata_helper_ito", BASE / "ito_engine.py")
silero_module = _load_module("sonata_helper_silero", BASE / "silero_engine.py")
spoken_words_module = _load_module("sonata_helper_spoken_words", BASE / "_spokenWords" / "__init__.py")
espeak_module = _load_module(
    "sonata_helper_espeak",
    BASE / "espeak_fallback_engine.py",
)
text_sanitization_module = _load_module(
    "sonata_helper_text_sanitization",
    BASE / "text_sanitization.py",
)

_BOUNDARY_RE = re.compile(r"(?<=[.!?…;:,])\s+")
from text_boundaries import safe_cut, TextBoundaryError
import fixed_digit_clips
import fixed_letter_clips

# Match the retained Rust splitter's upstream abbreviation set. This guard is
# Small-only: once a title is split by the helper, Rust cannot recover its name.
_POCKET_TITLES = frozenset(("Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "Rev.", "vs.", "e.g.", "i.e."))
_POCKET_TITLE_CONTEXT = max(map(len, _POCKET_TITLES)) + 1


def _small_pocket_clauses(text):
    start = 0
    for boundary in _BOUNDARY_RE.finditer(text):
        # A bounded suffix also proves the title is a whole word; do not
        # repeatedly scan the full prefix of a long Say All request.
        prefix = text[max(0, boundary.start() - _POCKET_TITLE_CONTEXT):boundary.start()].rsplit(None, 1)
        if prefix and prefix[-1] in _POCKET_TITLES:
            continue
        yield text[start:boundary.start()]
        start = boundary.end()
    yield text[start:]


def _pocket_title_safe_cut(text, maximum):
    cut = safe_cut(text, maximum)
    while True:
        prefix = text[:cut].rstrip()
        last_word = prefix.rsplit(None, 1)[-1] if prefix else ""
        if last_word not in _POCKET_TITLES:
            return cut
        # Move the cut before the title, never beyond the inference budget.
        title_start = len(prefix) - len(last_word)
        if not text[:title_start].strip():
            raise TextBoundaryError("Title and following word exceed the Pocket chunk budget")
        cut = title_start


def _sanitize_model_message(message):
    """Copy/normalize a request once before any engine receives it."""

    cleaned = dict(message)
    # Older/incomplete snapshots can explicitly contain None. dict.get's
    # default only handles a missing key; it does not replace that sentinel.
    # Normalize at the shared boundary and preserve intentional zero values.
    for name, default in (("rate", 50), ("volume", 100), ("pitch", 50),
                          ("playback_speed", 1.0)):
        if cleaned.get(name) is None:
            cleaned[name] = default
    cleaned["text"] = text_sanitization_module.sanitize_text(
        cleaned.get("text", "")
    )
    return cleaned


def _split_pocket_text(text, target=180, maximum=220, protect_titles=False):
    text = " ".join(str(text).split())
    if not text:
        return []
    if len(text) <= maximum:
        return [text]
    spans = []
    clauses = _small_pocket_clauses(text) if protect_titles else _BOUNDARY_RE.split(text)
    for span in clauses:
        while len(span) > maximum:
            cut = _pocket_title_safe_cut(span, maximum) if protect_titles else safe_cut(span, maximum)
            spans.append(span[:cut].strip())
            span = span[cut:].strip()
        if span:
            spans.append(span)
    result, current = [], ""
    for span in spans:
        candidate = span if not current else current + " " + span
        if current and len(candidate) > maximum:
            result.append(current)
            current = span
        else:
            current = candidate
        if len(current) >= target or current.endswith((".", "!", "?", "…")):
            result.append(current)
            current = ""
    if current:
        result.append(current)
    return result

def _split_sherpa_text(
    text,
    first_target=25,
    first_maximum=60,
    later_target=45,
    later_maximum=60,
):
    """Keep every native inference request short enough to cancel promptly."""
    lines = [
        " ".join(line.split())
        for line in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if line.strip()
    ]
    boundary_re = re.compile(r"(?<=[.!?\u2026;:,])\s+")
    spans = []
    for line in lines:
        for piece in boundary_re.split(line):
            piece = piece.strip()
            while len(piece) > first_maximum:
                cut = safe_cut(piece, first_maximum)
                spans.append(piece[:cut].strip())
                piece = piece[cut:].strip()
            if piece:
                spans.append(piece)
    result, current = [], ""
    for span in spans:
        target = first_target if not result else later_target
        maximum = first_maximum if not result else later_maximum
        candidate = span if not current else current + " " + span
        if current and len(candidate) > maximum:
            result.append(current)
            current = span
            target = later_target
        else:
            current = candidate
        if len(current) >= target:
            result.append(current)
            current = ""
    if current:
        result.append(current)
    return result

def _sherpa_chunk_silence_ms(text, requested_ms):
    """Keep natural sentence pauses without pausing at delivery boundaries."""
    has_sentence_ending = text.rstrip().endswith((".", "!", "?", "\u2026"))
    return requested_ms if has_sentence_ending else 0


def _prepare_silero_request(text, language, character_mode=False):
    """Use sourced words, without treating an alphabet as a word dictionary."""
    if not isinstance(text, str):
        raise silero_module.UnsupportedInputError("Silero text must be a string")
    if character_mode:
        packet = spoken_words_module.character_packet(text, language)
        unknown = [unit for unit, words, kind in packet if words is None]
        if unknown:
            points = sorted({ord(ch) for unit in unknown for ch in unit})
            raise silero_module.UnsupportedInputError("Character names unavailable: " + ", ".join("U+%04X" % code for code in points), points)
        expanded = spoken_words_module.join_character_packet(packet, language)
        if any(ch.isdecimal() for ch in expanded):
            raise silero_module.UnsupportedInputError("Unexpanded digits in character request")
        return expanded
    # Prefer a bounded bundled identity for an ordinary isolated letter too.
    # Resolve before NFC so unsupported character-mode reports retain raw units.
    isolated_words = spoken_words_module.isolated_character_words(text, language)
    if isolated_words is not None:
        return isolated_words
    # Preserve original codepoints for an unnamed isolated grapheme too.
    from sonata_helper_spoken_words.uniseg.graphemecluster import grapheme_clusters
    raw_units = iter(grapheme_clusters(text.strip()))
    raw_unit = next(raw_units, None)
    if raw_unit is not None and next(raw_units, None) is None:
        packet = spoken_words_module.character_packet(raw_unit, language)
        if any(words is None for _, words, _ in packet):
            points = sorted({ord(ch) for ch in raw_unit})
            raise silero_module.UnsupportedInputError("Character names unavailable: " + ", ".join("U+%04X" % code for code in points), points)
    text = unicodedata.normalize("NFC", text)
    code = spoken_words_module.locale_code(language)
    names = spoken_words_module._LETTERS.get(code, {})
    from sonata_helper_spoken_words.uniseg.graphemecluster import grapheme_clusters
    probe = text if character_mode else text.strip()
    isolated = len(list(grapheme_clusters(probe))) == 1 and not probe.isspace()
    key = spoken_words_module._letter_key(probe, language)
    punctuation_only = bool(probe) and not any(ch.isalnum() for ch in probe)
    if character_mode or isolated or key in names or punctuation_only:
        text = probe
        symbol_names = spoken_words_module.symbols(language)
        if key in names and len(key) > 1:
            expanded = names[key]
        else:
            if code in spoken_words_module._NATIVE_GRAPHEME_LANGUAGES:
                units = list(grapheme_clusters(text))
            elif code == 'sr':
                units = spoken_words_module._serbian_spelling_units(text)
            elif code == 'sw':
                units = spoken_words_module._swahili_spelling_units(text)
            elif code == 'inh':
                units = spoken_words_module._ingush_spelling_units(text)
            elif code == 'kaa':
                units = spoken_words_module._karakalpak_spelling_units(text)
            else:
                units = text
            unnamed = [unit for unit in units
                       if not (spoken_words_module._letter_key(unit, language) in names
                               or unit.isdecimal()
                               or (code in spoken_words_module._NATIVE_GRAPHEME_LANGUAGES
                                   and any(ch.isalpha() for ch in unit))
                               or symbol_names.get(unit))]
            if unnamed:
                codes = ", ".join("U+%04X" % ord(ch) for unit in unnamed for ch in unit)
                raise silero_module.UnsupportedInputError("Character names unavailable: " + codes, sorted({ord(ch) for unit in unnamed for ch in unit}))
            expanded = spoken_words_module.spell(text, language)
        missing = spoken_words_module.unresolved_spelling_units(text, language)
        if missing and key not in names:
            codes = ", ".join("U+%04X" % ord(ch) for unit in missing for ch in unit)
            raise silero_module.UnsupportedInputError("Character names unavailable: " + codes)
        if (expanded == text and not any(ch.isalnum() for ch in text)
                and text and (character_mode or not text.isspace())
                and text not in spoken_words_module.symbols(language)):
            codes = ", ".join("U+%04X" % ord(ch) for ch in text)
            raise silero_module.UnsupportedInputError("Character names unavailable: " + codes)
    else:
        expanded = spoken_words_module.basic(text, language)
    if any(ch.isdecimal() for ch in expanded):
        codes = sorted({"U+%04X" % ord(ch) for ch in expanded if ch.isdecimal()})
        # Report only decimals still present verbatim in the original source;
        # never infer a reverse position through number-word conversion.
        points = sorted({ord(ch) for ch in text if ch.isdecimal() and ch in expanded})
        raise silero_module.UnsupportedInputError("Number names unavailable: " + ", ".join(codes), points)
    return expanded


class ModelHost:
    _MODEL_FIELDS = (
        "sherpa_backend",
        "engine", "pocket", "tiny", "optispeech", "glowtts", "fastpitch",
        "matcha_fused", "mixer_tts", "nabra", "kokoro_misaki", "phoonnx", "sanotts", "ito", "silero",
        "sample_rate", "pocket_metrics", "pocket_switch_metrics", "pocket_banks",
        "pocket_active_voice", "pocket_active_speaker", "pocket_voice_state_cache",
        "options",
    )

    def __init__(self, command_pipe, event_pipe, authkey):
        self.command_pipe = command_pipe
        self.event_pipe = event_pipe
        self.authkey = authkey
        self.command = None
        self.events = None
        self.send_lock = threading.Lock()
        self.model_lock = threading.RLock()
        self.sherpa_backend = sherpa
        self.prepare_lock = threading.Lock()
        self.prepare_epoch = 0
        self.client_prepare_epoch = 0
        self.prepare_pending = None
        self.prepare_worker = None
        self.prepare_inflight = None
        self.prepare_closed = False
        self.schedule_lock = threading.RLock()
        self.worker = None
        self.pending_speech = None
        self.cancel_event = threading.Event()
        self.cancel_requested_at = None
        self.active_request = None
        self.engine = None
        self.pocket = None
        self.tiny = None
        self.optispeech = None
        self.glowtts = None
        self.fastpitch = None
        self.matcha_fused = None
        self.mixer_tts = None
        self.nabra = None
        self.kokoro_misaki = None
        self.phoonnx = None
        self.sanotts = None
        self.ito = None
        self.silero = None
        self.sample_rate = 24000
        self.pocket_metrics = None
        self.pocket_switch_metrics = None
        self.pocket_banks = {}
        # Keep the selected Pocket bank as non-evictable model state.  The
        # ordinary voice cache may be cleared or evicted; active speech must
        # not return to disk until the speaker changes or Pocket unloads.
        self.pocket_active_voice = None
        self.pocket_active_speaker = None
        # Event-oriented clients can alternate among several speakers for very
        # short utterances.  Keep a small set of prepared embeddings in memory
        # so switching does not reopen and reshape the same .npy files.
        self.pocket_voice_state_cache = OrderedDict()
        self.options = {
            "speaker": 0, "length_scale": 1.0,
            "noise_scale": 0.667, "noise_w": 0.8,
        }
        self.model_retention_enabled = False
        self.model_retention_count = 1
        self.model_cache = OrderedDict()
        self.current_model_key = None
        self.current_model_result = None

    def _snapshot_model(self):
        state = {name: getattr(self, name) for name in self._MODEL_FIELDS}
        state["options"] = dict(self.options)
        return state

    def _reset_model_fields(self):
        self.engine = self.pocket = self.tiny = self.optispeech = None
        self.glowtts = self.fastpitch = self.matcha_fused = None
        self.mixer_tts = self.nabra = self.kokoro_misaki = None
        self.phoonnx = self.sanotts = self.ito = None
        self.silero = None
        self.sample_rate = 24000
        self.pocket_metrics = self.pocket_switch_metrics = None
        self.pocket_banks = {}
        self.pocket_active_voice = self.pocket_active_speaker = None
        self.pocket_voice_state_cache = OrderedDict()
        self.options = {"speaker": 0, "length_scale": 1.0, "noise_scale": 0.667, "noise_w": 0.8}

    @staticmethod
    def _close_model_state(state, model_key=None):
        if state.get("engine") == "sherpa" and model_key and model_key.startswith("load_sherpa:"):
            state.get("sherpa_backend", sherpa).drop_voice(model_key[len("load_sherpa:"):])
        seen = set()
        for name in ("pocket", "tiny", "optispeech", "glowtts", "fastpitch",
                     "matcha_fused", "mixer_tts", "nabra", "kokoro_misaki",
                     "phoonnx", "sanotts", "ito", "silero"):
            item = state.get(name)
            if item is None or id(item) in seen:
                continue
            seen.add(id(item))
            close = getattr(item, "close", None)
            if callable(close):
                close()

    def _trim_model_cache(self):
        limit = self.model_retention_count if self.model_retention_enabled else 0
        while len(self.model_cache) > limit:
            key, entry = self.model_cache.popitem(last=False)
            self._close_model_state(entry["state"], key)

    def _close_all_models(self):
        current_state = self._snapshot_model()
        if current_state.get("engine") == "sherpa":
            self.sherpa_backend.deactivate_voice(False)
        self._close_model_state(current_state, self.current_model_key)
        for key, entry in self.model_cache.items():
            self._close_model_state(entry["state"], key)
        self.model_cache.clear()
        self._reset_model_fields()
        self.current_model_key = None
        self.current_model_result = None

    def set_model_retention(self, enabled, count):
        if not enabled:
            self.invalidate_preparation()
        self.model_retention_enabled = bool(enabled)
        self.model_retention_count = max(1, min(16, int(count or 1)))
        with self.prepare_lock:
            self.sherpa_backend.set_retention(self.model_retention_count if self.model_retention_enabled else 0)
            self._trim_model_cache()
        return {"enabled": self.model_retention_enabled, "count": self.model_retention_count}

    def _model_key(self, command, message):
        if command == "load_pocket":
            if str(message.get('bundle','')).startswith('africa-tts-'):
                from sonata_africa import language
                language(message['bundle'])  # validate before sharing anything
                settings=message.get('parameters',{})
                fingerprint=json.dumps({k:settings.get(k) for k in ('temperature','lsd_steps','eos_threshold')},sort_keys=True)
                return 'pocket-africa:'+os.path.normcase(os.path.realpath(message['model_dir']))+':'+fingerprint
            return "pocket:" + str(message["voice_id"])
        return command + ":" + os.path.normcase(os.path.abspath(message["config_path"]))

    def _switch_cached_model(self, command, message, loader):
        if self._model_key(command, message) == self.current_model_key and self.current_model_result is not None:
            if command=='load_pocket' and str(message.get('bundle','')).startswith('africa-tts-'):
                return self._activate_africa_language(message)
            return self.current_model_result
        with self.prepare_lock:
            inflight = self.prepare_inflight
        if inflight is not None and inflight[0] == self._model_key(command, message):
            if not inflight[1].wait(85):
                raise RuntimeError("The requested reserve model is still loading")
        # Preparation commits reserve state under this lock. Stop inference before
        # acquiring it; the inference worker also owns it while generating.
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            return self._switch_cached_model_locked(command, message, loader)

    def _switch_cached_model_locked(self, command, message, loader):
        key = self._model_key(command, message)
        if key == self.current_model_key and self.current_model_result is not None:
            if command=='load_pocket' and str(message.get('bundle','')).startswith('africa-tts-'):
                return self._activate_africa_language(message)
            return self.current_model_result
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        # Tiny's US/UK profiles select one verified graph, not two resident
        # models. Activate before the generic different-model teardown below.
        # The loader revalidates the complete profile/assets before mutation.
        active_tiny = getattr(self.phoonnx, "kale_tiny", None)
        if command == "load_phoonnx" and self.engine == "phoonnx" and active_tiny is not None:
            path = Path(message["config_path"]).resolve()
            if path.parent == active_tiny.root:
                config = json.loads(path.read_text(encoding="utf-8"))
                if config.get("pipeline") == "kale_tiny_onnx":
                    result = loader(message)
                    self.current_model_key = key
                    self.current_model_result = result
                    return result
        if self.current_model_key is not None:
            state = self._snapshot_model()
            if state.get("engine") == "sherpa":
                self.sherpa_backend.deactivate_voice(self.model_retention_enabled)
            if self.model_retention_enabled:
                self.model_cache[self.current_model_key] = {
                    "state": state, "result": self.current_model_result,
                }
                self.model_cache.move_to_end(self.current_model_key)
            else:
                self._close_model_state(state, self.current_model_key)
        self._reset_model_fields()
        # The previous engine has been detached. A failed replacement must not
        # leave its old key/result claiming that released engine is still warm.
        self.current_model_key = None
        self.current_model_result = None
        cached = self.model_cache.pop(key, None)
        if cached is not None:
            for name, value in cached["state"].items():
                setattr(self, name, value)
            self.current_model_key = key
            self.current_model_result = cached["result"]
            if command == "load_sherpa":
                info = self.sherpa_backend.ensure_voice(message["config_path"]).result()
                self.sample_rate = int(info.audio.sample_rate)
            if command == "load_pocket" and self.pocket_banks != {int(k): v for k, v in message["banks"].items()}:
                self.current_model_result = self.update_pocket_voices(message)
            if command=='load_pocket' and str(message.get('bundle','')).startswith('africa-tts-'):
                self.current_model_result=self._activate_africa_language(message)
            self._trim_model_cache()
            return self.current_model_result
        try:
            result = loader(message)
        except Exception:
            # A reserve may have consumed the memory required by the requested
            # model. Discard every inactive model and make one clean retry.
            for cached_key, entry in self.model_cache.items():
                self._close_model_state(entry["state"], cached_key)
            self.model_cache.clear()
            partial_state = self._snapshot_model()
            if partial_state.get("engine") == "sherpa":
                self.sherpa_backend.deactivate_voice(False)
            self._close_model_state(partial_state, key)
            self.sherpa_backend.clear_warm_models()
            self._reset_model_fields()
            result = loader(message)
        self.current_model_key = key
        self.current_model_result = result
        self._trim_model_cache()
        return result

    def invalidate_preparation(self, closing=False):
        """Native construction may finish, but stale work can never activate."""
        with self.prepare_lock:
            self.prepare_epoch += 1
            self.prepare_pending = None
            self.prepare_closed = self.prepare_closed or closing

    def prepare_model(self, command, message):
        allowed = {"load_sherpa", "load_pocket", "load_tiny", "load_sanotts",
                   "load_optispeech", "load_glowtts", "load_fastpitch",
                   "load_matcha_fused", "load_mixer_tts", "load_silero",
                   "load_nabra", "load_kokoro_misaki", "load_phoonnx", "load_ito"}
        if command not in allowed or not self.model_retention_enabled:
            return {"accepted": False}
        key = self._model_key(command, message)
        # The request is only a hint. Do not wait for current inference, change
        # options, start another helper, download anything or select a voice.
        if key == self.current_model_key or key in self.model_cache:
            return {"accepted": True, "already_warm": True}
        with self.prepare_lock:
            if self.prepare_closed:
                return {"accepted": False}
            if (self.prepare_inflight is not None and self.prepare_inflight[0] == key
                    and self.prepare_inflight[2] == self.prepare_epoch):
                return {"accepted": True, "loading": True}
            self.prepare_epoch += 1
            self.prepare_pending = (self.prepare_epoch, command, dict(message), key)
            if self.prepare_worker is None or not self.prepare_worker.is_alive():
                self.prepare_worker = threading.Thread(target=self._prepare_models,
                    name="SonataReserveLoader", daemon=True)
                self.prepare_worker.start()
        return {"accepted": True}

    def _prepare_models(self):
        while True:
            with self.prepare_lock:
                job = self.prepare_pending
                self.prepare_pending = None
                if job is None or self.prepare_closed:
                    self.prepare_worker = None
                    return
                ready = threading.Event()
                self.prepare_inflight = (job[3], ready, job[0])
            epoch, command, message, key = job
            candidate = None
            state = None
            started = time.perf_counter()
            status = "discarded"
            try:
                with self.model_lock:
                    if not self.model_retention_enabled or key == self.current_model_key or key in self.model_cache:
                        continue
                    # The constructing model occupies one of the user's reserve
                    # slots, not an uncounted additional cache allocation.
                    while len(self.model_cache) >= self.model_retention_count:
                        old_key, old = self.model_cache.popitem(last=False)
                        self._close_model_state(old["state"], old_key)
                candidate = ModelHost("reserve-only", "reserve-only", b"")
                if command == "load_sherpa":
                    # Sherpa's compatibility module has mutable singleton state.
                    # A private module owns the reserve handle; never temporarily
                    # swap the speaking backend or its language/options.
                    spec = importlib.util.spec_from_file_location("_sonata_reserve_sherpa", BASE / "helper_sherpa_backend.py")
                    backend = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(backend)
                    candidate.sherpa_backend = backend
                result = getattr(candidate, command)(message)
                state = candidate._snapshot_model()
                with self.model_lock:
                    with self.prepare_lock:
                        valid = (epoch == self.prepare_epoch and not self.prepare_closed
                                 and self.model_retention_enabled)
                        if valid and key != self.current_model_key and key not in self.model_cache:
                            self.model_cache[key] = {"state": state, "result": result}
                            state = None
                            status = "ready"
                            self._trim_model_cache()
            except Exception as error:
                status = "failed"
                # Speculation must not report a speech-request error or discard
                # the active/resident models to retry an allocation failure.
                self._report_preparation({"event":"model_prepared", "status":status,
                                          "model_key":key, "error":str(error)})
            finally:
                try:
                    if state is not None:
                        self._close_model_state(state, key)
                    elif candidate is not None and status == "failed":
                        self._close_model_state(candidate._snapshot_model(), key)
                    if status != "failed":
                        self._report_preparation({"event":"model_prepared", "status":status,
                                                  "model_key":key, "load_ms":int((time.perf_counter()-started)*1000)})
                finally:
                    with self.prepare_lock:
                        self.prepare_inflight = None
                        ready.set()

    def _report_preparation(self, message):
        try:
            self.send(message)
        except (EOFError, OSError):
            # A helper connection can close while an uncancellable constructor
            # finishes. Do not strand demand waiters or restart a dead connection.
            pass

    def send(self, message):
        with self.send_lock:
            self.events.send(message)

    def stop_generation(self, wait=False):
        if not self.cancel_event.is_set():
            self.cancel_requested_at = time.perf_counter()
        self.cancel_event.set()
        cancel = getattr(self.pocket, "cancel", None)
        if cancel is not None:
            cancel()
        with self.schedule_lock:
            pending = self.pending_speech
            self.pending_speech = None
        if pending is not None:
            self.send({"event": "cancelled", "request_id": pending["request_id"]})
        if wait and self.worker and self.worker.is_alive():
            self.worker.join(3.0)
        return not (self.worker and self.worker.is_alive())

    def schedule_speech(self, message):
        """Keep the command pipe responsive and retain only the newest speech."""
        message["_queued_at"] = time.perf_counter()
        with self.schedule_lock:
            if self.worker is not None and self.worker.is_alive():
                replaced = self.pending_speech
                self.pending_speech = message
                if not self.cancel_event.is_set():
                    self.cancel_requested_at = time.perf_counter()
                self.cancel_event.set()
                if replaced is not None:
                    self.send({"event": "cancelled", "request_id": replaced["request_id"]})
                return
            self._start_speech_locked(message)

    def _start_speech_locked(self, message):
        # Register the request and its cancellation token before the worker
        # starts.  Creating a new token inside synthesize allowed a cancel
        # arriving between thread.start() and synthesize() to be overwritten.
        self.cancel_event = threading.Event()
        self.cancel_requested_at = None
        self.active_request = message["request_id"]
        self.worker = threading.Thread(
            target=self._run_scheduled_speech,
            args=(message,),
            name="SonataInference",
            daemon=True,
        )
        self.worker.start()

    def _run_scheduled_speech(self, message):
        try:
            self.synthesize(message)
        finally:
            with self.schedule_lock:
                next_message = self.pending_speech
                self.pending_speech = None
                self.worker = None
                if next_message is not None:
                    self._start_speech_locked(next_message)

    def cancel_speech(self, speech_id=None):
        self.invalidate_preparation()
        with self.schedule_lock:
            if self.pending_speech is not None and (
                speech_id is None or self.pending_speech["request_id"] == speech_id
            ):
                pending = self.pending_speech
                self.pending_speech = None
                self.send({"event": "cancelled", "request_id": pending["request_id"]})
            if speech_id is None or self.active_request == speech_id:
                if not self.cancel_event.is_set():
                    self.cancel_requested_at = time.perf_counter()
                self.cancel_event.set()
                cancel = getattr(self.pocket, "cancel", None)
                if cancel is not None:
                    cancel()

    def _release_matcha_fused(self):
        if self.silero:
            self.silero.close()
            self.silero = None
        if self.matcha_fused:
            self.matcha_fused.close()
            self.matcha_fused = None
        if self.mixer_tts:
            self.mixer_tts.close()
            self.mixer_tts = None
        if self.nabra:
            self.nabra.close()
            self.nabra = None
        if self.kokoro_misaki:
            self.kokoro_misaki.close()
            self.kokoro_misaki = None
        if self.phoonnx:
            self.phoonnx.close()
            self.phoonnx = None
        if self.sanotts:
            self.sanotts.close()
            self.sanotts = None
        if self.ito:
            self.ito.close()
            self.ito = None

    def load_ito(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.ito = ito_module.ItoEngine(
                config_path, message.get("espeak_data_parent")
            )
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = self.optispeech = self.glowtts = self.fastpitch = None
            self.engine = "ito"
            self.sample_rate = self.ito.sample_rate
            self.options.update({"speaker": 0})
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": True,
                "sample_rate": self.sample_rate,
                "speakers": {0: config.get("name", "Ito")},
                "options": dict(self.options),
            }

    def load_sherpa(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            info = self.sherpa_backend.ensure_voice(message["config_path"]).result()
            self.engine = "sherpa"
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = None
            self.optispeech = None
            self.glowtts = None
            self.fastpitch = None
            self._release_matcha_fused()
            self.sample_rate = int(info.audio.sample_rate)
            self.options.update(vars(info.synth_options))
            return {
                "voice_id": info.voice_id,
                "supports_streaming_output": info.supports_streaming_output,
                "sample_rate": info.audio.sample_rate,
                "speakers": info.speakers,
                "options": dict(self.options),
            }

    def load_tiny(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            root = config_path.parent
            self.tiny = tiny_module.TinyTTSEngine(
                root / config.get("model_dir", "onnx"),
                root / config.get("cmudict", "cmudict.rep"),
                root / config.get("symbols", "symbols.py"),
            )
            self.pocket = None
            self.pocket_active_voice = None
            self.engine = "tiny"
            self.optispeech = None
            self.glowtts = None
            self.fastpitch = None
            self.sample_rate = tiny_module.SAMPLE_RATE
            return {
                "voice_id": config.get("id", root.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": {},
                "options": dict(self.options),
            }

    def load_optispeech(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.optispeech = optispeech_module.OptiSpeechEngine(
                config_path,
                message["espeak_dll"],
                message["espeak_data_parent"],
            )
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = None
            self.glowtts = None
            self.fastpitch = None
            self.engine = "optispeech"
            self.sample_rate = self.optispeech.sample_rate
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": {},
                "options": dict(self.options),
            }

    def load_glowtts(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.glowtts = glowtts_module.GlowTTSEngine(
                config_path,
                message.get("espeak_dll"),
                message.get("espeak_data_parent"),
            )
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = None
            self.optispeech = None
            self.fastpitch = None
            self.engine = "glowtts"
            self.sample_rate = self.glowtts.sample_rate
            self.options.update({
                "noise_scale": self.glowtts.default_noise_scale,
                "length_scale": self.glowtts.default_length_scale,
                "noise_w": 0.8,
                "speaker": 0,
            })
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": {},
                "options": dict(self.options),
            }

    def load_fastpitch(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.fastpitch = fastpitch_module.FastPitchEngine(config_path)
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = None
            self.optispeech = None
            self.glowtts = None
            self.engine = "fastpitch"
            self.sample_rate = self.fastpitch.sample_rate
            speakers = {
                int(key): value
                for key, value in (config.get("speakers") or {}).items()
            }
            self.options.update({
                "length_scale": 1.0,
                "noise_scale": 0.667,
                "noise_w": 0.8,
                "speaker": int(config.get("default_speaker", 0)),
            })
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": speakers,
                "options": dict(self.options),
            }

    def load_matcha_fused(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.matcha_fused = matcha_fused_module.MatchaFusedEngine(
                config_path,
                message.get("espeak_dll"),
                message.get("espeak_data_parent"),
            )
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = None
            self.optispeech = None
            self.glowtts = None
            self.fastpitch = None
            self.engine = "matcha_fused"
            self.sample_rate = self.matcha_fused.sample_rate
            speakers = {
                int(key): value for key, value in (config.get("speakers") or {}).items()
            }
            self.options.update({
                "length_scale": self.matcha_fused.default_length_scale,
                "noise_scale": self.matcha_fused.default_temperature,
                "noise_w": 0.8,
                "speaker": int(config.get("default_speaker", 0)),
            })
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": speakers,
                "options": dict(self.options),
            }

    def load_silero(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            self.silero = silero_module.SileroEngine(message["config_path"])
            self.engine = "silero"
            self.sample_rate = self.silero.sample_rate
            config = self.silero.config
            self.options.update({"speaker": int(config.get("default_speaker", min(self.silero.speakers)))})
            if self.options["speaker"] not in self.silero.speakers:
                raise ValueError("Silero default voice is unavailable")
            return {
                "voice_id": config.get("id", Path(message["config_path"]).parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": self.silero.speakers,
                "options": dict(self.options),
            }

    def load_mixer_tts(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.mixer_tts = mixer_tts_module.MixerTTSEngine(
                config_path,
                message.get("espeak_dll"),
                message.get("espeak_data_parent"),
            )
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = None
            self.optispeech = None
            self.glowtts = None
            self.fastpitch = None
            self.engine = "mixer_tts"
            self.sample_rate = self.mixer_tts.sample_rate
            speakers = {
                int(key): value
                for key, value in (config.get("speakers") or {}).items()
            }
            self.options.update({"speaker": int(config.get("default_speaker", 0))})
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": speakers,
                "options": dict(self.options),
            }

    def load_nabra(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.nabra = nabra_module.NabraOnnxEngine(
                config_path,
                message.get("espeak_dll"),
                message.get("espeak_data_parent"),
            )
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = None
            self.optispeech = None
            self.glowtts = None
            self.fastpitch = None
            self.engine = "nabra"
            self.sample_rate = self.nabra.sample_rate
            self.options.update({"speaker": 0})
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": {0: "af_msa"},
                "options": dict(self.options),
            }

    def load_kokoro_misaki(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.kokoro_misaki = kokoro_misaki_module.KokoroMisakiEngine(
                config_path,message.get('espeak_dll'),message.get('espeak_data_parent'))
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = self.optispeech = self.glowtts = self.fastpitch = None
            self.engine = "kokoro_misaki"
            self.sample_rate = self.kokoro_misaki.sample_rate
            self.options.update({"speaker": min(self.kokoro_misaki.speakers)})
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": dict(self.kokoro_misaki.speakers),
                "options": dict(self.options),
            }

    def load_sanotts(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.sanotts = sanotts_module.SanoTTSEngine(
                config_path,
                message.get("espeak_dll"),
                message.get("espeak_data_parent"),
            )
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = None
            self.optispeech = None
            self.glowtts = None
            self.fastpitch = None
            self.engine = "sanotts"
            self.sample_rate = self.sanotts.sample_rate
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": {},
                "options": dict(self.options),
            }

    def load_phoonnx(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            old_phoonnx = self.phoonnx
            old_tiny = getattr(old_phoonnx, 'kale_tiny', None)
            if not (old_tiny is not None and old_phoonnx.try_reconfigure_tiny(config_path, config)):
                # Construct first:failure must not close the prior Tiny model.
                if old_tiny is None:
                    self._release_matcha_fused()
                replacement = phoonnx_module.PhoonnxEngine(config_path, espeak_data_parent=message.get("espeak_data_parent"))
                if old_tiny is not None:
                    self._release_matcha_fused()
                self.phoonnx = replacement
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = self.optispeech = self.glowtts = self.fastpitch = None
            self.engine = "phoonnx"
            self.sample_rate = self.phoonnx.sample_rate
            self.options.update({"speaker": int(config.get("default_speaker", 0))})
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": config.get("pipeline") in {"phonon_native", "phonon_compact_native", "phonon_public_native", "kokoro_streaming", "kale_nano_onnx", "pawp_ne_onnx", "kale_tiny_onnx", "tiny_swara_onnx", "linnet_native"},
                "sample_rate": self.sample_rate,
                "speakers": {int(k):v for k,v in config.get("speakers", {"0":"Default speaker"}).items()},
                "options": dict(self.options),
            }

    def _activate_africa_language(self,message):
        # Only actual activation changes pronunciation/banks. prepare_model's
        # same-model hint remains a no-op while current speech is playing.
        if not self.stop_generation(wait=True):
            raise RuntimeError('The previous Sonata utterance is still stopping')
        with self.model_lock:
            if self.engine!='pocket' or not getattr(self.pocket,'_africa_languages',()):
                raise ValueError('Africa model identity mismatch')
            self.pocket.set_africa_language(message['bundle'])
            self.current_model_result=self.update_pocket_voices(message)
            self.current_model_result['shared_model_reused']=True
            return self.current_model_result

    def load_pocket(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            self.pocket_voice_state_cache.clear()
            model_dir = Path(message["model_dir"])
            parameters = message["parameters"]
            # Internal target,not a user setting. Actual fixed-step/safety
            # constraints belong to the verified selected model,not text shape.
            from sonata_pocket_parameters import internal_steps
            parameters = dict(parameters, lsd_steps=internal_steps(message.get('bundle')))
            if message.get("runtime") == "rust":
                self.pocket = pocket_rust_module.PocketTTSRust(
                    models_dir=model_dir, language=message["bundle"],
                    temperature=float(parameters["temperature"]),
                    eos_threshold=float(parameters["eos_threshold"]),
                )
            elif (model_dir / "bundle.json").is_file():
                pocket_arguments = {
                    "models_dir": model_dir,
                    "language": message.get("bundle", "english_2026-04"),
                    "tokenizer_path": message.get("tokenizer_path"),
                    "precision": "int8",
                    "temperature": float(parameters["temperature"]),
                    "lsd_steps": int(parameters["lsd_steps"]),
                    "eos_threshold": float(parameters["eos_threshold"]),
                }
                # Standard Pocket graphs stay on C++; the explicitly identified
                # four-layer Mandarin contract has its own ONNX adapter. Never
                # hide a damaged DLL behind a different inference fallback.
                if pocket_arguments['language']=='persian-v2-public-087cf633':
                    from pocket_clone_factory import create_pocket_engine
                    self.pocket=create_pocket_engine(**pocket_arguments)
                else:self.pocket = pocket_cpp_module.create_pocket_engine(**pocket_arguments)
            else:
                # Existing test106 English installations use the original
                # flat ONNX export. Keep them usable until the user installs
                # the newer April 2026 English bundle.
                self.pocket = pocket_legacy_module.PocketTTSOnnx(
                    models_dir=model_dir,
                    tokenizer_path=message["tokenizer_path"],
                    precision="int8",
                    temperature=float(parameters["temperature"]),
                    lsd_steps=int(parameters["lsd_steps"]),
                    eos_threshold=float(parameters["eos_threshold"]),
                )
            self.pocket._sonata_bundle = message.get('bundle')
            if getattr(self.pocket, '_africa_languages', ()):
                self.pocket.lsd_steps = 1  # Proven4-step short-word regression hold.
            self.pocket_banks = {int(k): v for k, v in message["banks"].items()}
            self.engine = "pocket"
            self.tiny = None
            self.optispeech = None
            self.glowtts = None
            self.fastpitch = None
            self.sample_rate = int(message.get("sample_rate", 24000))
            self.options["speaker"] = int(message.get("speaker", 0))
            self._pin_pocket_speaker(self.options["speaker"])
            return {
                "voice_id": message["voice_id"],
                "supports_streaming_output": True,
                "sample_rate": int(message.get("sample_rate", 24000)),
                "speakers": {int(k): v for k, v in message["speakers"].items()},
                "options": dict(self.options),
            }

    def update_pocket_voices(self, message):
        """Replace Pocket's bank map without rebuilding the loaded model."""
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            if self.engine != "pocket" or self.pocket is None:
                raise RuntimeError("PocketTTS is not the active Sonata model")
            banks = {int(k): v for k, v in message["banks"].items()}
            speakers = {int(k): v for k, v in message["speakers"].items()}
            if not banks or set(banks) != set(speakers):
                raise RuntimeError("PocketTTS received an invalid voice-bank update")
            for path in banks.values():
                if not Path(path).is_file():
                    raise RuntimeError("PocketTTS voice bank is unavailable")
            speaker = int(message.get("speaker", 0))
            if speaker not in banks:
                speaker = min(banks)
            previous_paths = {
                os.path.normcase(os.path.abspath(os.fspath(path)))
                for path in self.pocket_banks.values()
            }
            self.pocket_banks = banks
            # A cloned voice may replace an existing file at the same path.
            # Discard cached embeddings so its new contents take effect now.
            cache = getattr(self.pocket, "_voice_cache", None)
            if cache is not None:
                cache.clear()
            state_cache = getattr(self.pocket, "_voice_state_cache", None)
            if state_cache is not None:
                state_cache.clear()
            self.pocket_voice_state_cache.clear()
            self.options["speaker"] = speaker
            self._pin_pocket_speaker(speaker)
            prepare_cache = getattr(self.pocket, "prepare_voice_cache", None)
            if callable(prepare_cache):
                for path in banks.values():
                    normalized = os.path.normcase(os.path.abspath(os.fspath(path)))
                    if normalized not in previous_paths:
                        prepare_cache(path)
            return {
                "voice_id": message["voice_id"],
                "supports_streaming_output": True,
                "sample_rate": self.sample_rate,
                "speakers": speakers,
                "options": dict(self.options),
            }

    def _pin_pocket_speaker(self, speaker):
        """Load the selected Pocket bank into non-evictable memory."""
        speaker = int(speaker)
        bank = self.pocket_banks.get(speaker)
        if not bank or not Path(bank).is_file():
            raise RuntimeError("PocketTTS voice bank is unavailable")
        cache_key = os.path.normcase(os.path.abspath(os.fspath(bank)))
        prepared = self.pocket_voice_state_cache.pop(cache_key, None)
        cache_hit = prepared is not None
        if prepared is None:
            if hasattr(self.pocket, "prepare_voice_state"):
                prepared = self.pocket.prepare_voice_state(bank)
            else:
                embeddings = self.pocket._get_voice_embeddings(bank)
                prepared = np.array(embeddings, copy=True)
        self.pocket_voice_state_cache[cache_key] = prepared
        while len(self.pocket_voice_state_cache) > POCKET_SPEAKER_CACHE_SIZE:
            self.pocket_voice_state_cache.popitem(last=False)
        self.pocket_active_voice = prepared
        self.pocket_active_speaker = speaker
        prepare_cache = getattr(self.pocket, "prepare_voice_cache", None)
        if callable(prepare_cache):
            prepared = prepare_cache(prepared)
            self.pocket_voice_state_cache[cache_key] = prepared
            self.pocket_active_voice = prepared
        return cache_hit

    def set_options(self, values):
        phonon=getattr(self.phoonnx,'phonon',None) if self.engine=='phoonnx' else None
        if phonon is not None and values.get('speaker') is not None:
            phonon.validate_speaker(values['speaker'])
        if self.engine == "silero" and values.get("speaker") is not None:
            selected = int(values["speaker"])
            if selected not in self.silero.speakers:
                raise ValueError("Requested Silero voice is unavailable")
        if (
            self.engine == "pocket"
            and values.get("speaker") is not None
            and int(values["speaker"]) != int(self.options.get("speaker", 0))
        ):
            self._pin_pocket_speaker(values["speaker"])
        self.options.update({k: v for k, v in values.items() if v is not None})
        if self.engine == "sherpa":
            self.sherpa_backend.set_synth_options("active", **values).result()
        return dict(self.options)

    def synthesize(self, message):
        request_id = message["request_id"]
        started_at = time.perf_counter()
        first_audio_at = None
        chunk_count = 0
        lookahead_wait_ms = 0
        captured_pcm = bytearray()
        event = "error"
        fallback_engine = None
        self.fixed_digit_metrics = None
        original_text = message.get("text", "")
        input_chars = len(original_text) if isinstance(original_text, str) else 0

        def emit_audio(pcm):
            nonlocal first_audio_at
            if not pcm or self.cancel_event.is_set():
                return
            if first_audio_at is None:
                first_audio_at = time.perf_counter()
            if os.environ.get("SONATA_TEST_CAPTURE_DIR"):
                captured_pcm.extend(pcm)
            self.send({"event": "audio", "request_id": request_id, "pcm": pcm})

        try:
            if not isinstance(message.get("text", ""), str):
                if self.engine == "silero":
                    raise silero_module.UnsupportedInputError("Silero text must be a string")
                raise TypeError("Speech text must be a string")
            message = _sanitize_model_message(message)
            fallback_engine = message.get("fallback_engine")
            if fallback_engine == "espeak":
                chunk_count = self._synthesize_espeak(message, emit_audio)
            elif self.engine == "pocket":
                chunk_count = self._synthesize_pocket(message, emit_audio)
            elif self.engine == "sherpa":
                chunk_count, lookahead_wait_ms = asyncio.run(
                    self._synthesize_sherpa(message, emit_audio)
                )
            elif self.engine == "tiny":
                chunk_count = self._synthesize_tiny(message, emit_audio)
            elif self.engine == "sanotts":
                chunk_count = self._synthesize_sanotts(message, emit_audio)
            elif self.engine == "optispeech":
                chunk_count = self._synthesize_optispeech(message, emit_audio)
            elif self.engine == "glowtts":
                chunk_count = self._synthesize_glowtts(message, emit_audio)
            elif self.engine == "fastpitch":
                chunk_count = self._synthesize_fastpitch(message, emit_audio)
            elif self.engine == "matcha_fused":
                chunk_count = self._synthesize_matcha_fused(message, emit_audio)
            elif self.engine == "mixer_tts":
                chunk_count = self._synthesize_mixer_tts(message, emit_audio)
            elif self.engine == "silero":
                chunk_count = self._synthesize_silero(message, emit_audio)
            elif self.engine == "nabra":
                chunk_count = self._synthesize_nabra(message, emit_audio)
            elif self.engine == "kokoro_misaki":
                chunk_count = self._synthesize_kokoro_misaki(message, emit_audio)
            elif self.engine == "phoonnx":
                chunk_count = 0
                if self.phoonnx.config.get("pipeline") == "kokoro_streaming":
                    accelerated = float(message.get("playback_speed", 1.0)) > 1.0
                    reserve = []; reserve_bytes = 0
                    for text in _split_sherpa_text(message["text"]):
                        if self.cancel_event.is_set():break
                        for pcm in self.phoonnx.stream(text, self.cancel_event.is_set,
                                speaker=self.options.get("speaker", 3), playback_speed=message.get("playback_speed", 1.0)):
                            if self.cancel_event.is_set():break
                            if accelerated:
                                reserve_bytes += len(pcm)
                                if reserve_bytes > 8*1024*1024:
                                    raise TextBoundaryError("Kokoro fast-playback reserve budget exceeded")
                                reserve.append(pcm)
                            else:emit_audio(pcm)
                            chunk_count += 1
                    if accelerated and not self.cancel_event.is_set():
                        emit_audio(b"".join(reserve))
                    if message.get("silence_ms") and not self.cancel_event.is_set():
                        emit_audio(bytes(int(self.sample_rate*message["silence_ms"]/1000)*2))
                else:
                    pipeline=self.phoonnx.config.get('pipeline')
                    requested_speaker=(message.get('speaker') if pipeline in ('phonon_native','phonon_public_native')
                        and message.get('speaker') is not None else self.options.get('speaker',0))
                    if pipeline in ('klein_onnx','apptor_onnx'):
                        model_text = message['text']
                        # Check before sanitation/splitting can erase context.
                        # Accept only one raw glyph or the same glyph followed
                        # by the two ASCII spaces added by the pinned NVDA callers.
                        if (pipeline == 'klein_onnx'
                                and not message.get('character_mode')
                                and isinstance(original_text, str)
                                and (len(original_text) == 1
                                     or (len(original_text) == 3 and original_text[1:] == '  '))):
                            raw_glyph = original_text[0]
                            language = self.phoonnx.config.get('lightweight_language')
                            if language in ('fr', 'it') and '\uff10' <= raw_glyph <= '\uff19':
                                # Unicode U+FF10–19 are exact width aliases, not
                                # a license to normalize other digits or forms.
                                model_text = chr(ord(raw_glyph) - 0xFEE0)
                        # Reuse the established word-safe splitter to stay
                        # within these new graphs' 512-token training window.
                        # Their bounded native cancellation permits a longer
                        # natural phrase than Junco's existing short window.
                        texts=_split_sherpa_text(model_text,first_target=180,
                            first_maximum=220,later_target=180,later_maximum=220)
                    elif pipeline=='linnet_native':
                        # Keep each native session below its24s output budget;
                        # never split inside a protected lexical unit or hide
                        # a true cap as successful EOS. Dictionary has run once.
                        texts=_split_sherpa_text(message['text'],first_target=180,
                            first_maximum=220,later_target=180,later_maximum=220)
                    else:
                        texts=(_split_sherpa_text(message['text']) if pipeline=='junco_onnx' else (message['text'],))
                    for text in texts:
                        if self.cancel_event.is_set():break
                        for pcm in self.phoonnx.stream(text, self.cancel_event.is_set, speaker=requested_speaker):
                            if self.cancel_event.is_set():
                                break
                            emit_audio(pcm)
                            chunk_count += 1
            elif self.engine == "ito":
                chunk_count = self._synthesize_ito(message, emit_audio)
            else:
                raise RuntimeError("No Sonata model is loaded")
            event = "cancelled" if self.cancel_event.is_set() else "audio_end"
            self.send({"event": event, "request_id": request_id})
        except (Exception, SystemExit) as error:
            boundary_failure = isinstance(error, TextBoundaryError)
            unsupported = self.engine == "silero" and isinstance(error, silero_module.UnsupportedInputError)
            if (self.engine == "silero" or fallback_engine == "espeak") and self.cancel_event.is_set():
                event = "cancelled"
                self.send({"event": "cancelled", "request_id": request_id})
            else:
                silero_failure = self.engine == "silero" and not fallback_engine and not boundary_failure
                self.send({
                    "event": "error", "request_id": request_id,
                    "error": ("Silero could not complete this utterance (%s)" % type(error).__name__
                              if silero_failure and not unsupported else str(error)),
                    "traceback": ("".join(traceback.format_tb(error.__traceback__))
                                  if silero_failure else traceback.format_exc()),
                    "error_code": (getattr(error,'linnet_error_code',None) if self.engine=='phoonnx' and getattr(self.phoonnx,'linnet',None)is not None and getattr(error,'linnet_error_code',None)in {'linnet_native_error','linnet_input_error','linnet_speaker_error','linnet_frame_cap','linnet_empty_audio'} else
                                   "phonon_bank_error" if getattr(error,'phonon_bank_error',False) else "text_boundary_error" if boundary_failure else
                                   "unsupported_silero_input" if unsupported else
                                   "silero_request_error" if silero_failure else
                                     "espeak_request_error" if fallback_engine == "espeak" else None),
                    "partial_audio": first_audio_at is not None,
                    "unsupported_codepoints": list(getattr(error, "unsupported_codepoints", ())) if unsupported else [],
                })
        finally:
            finished_at = time.perf_counter()
            queued_at = message.get("_queued_at", started_at)
            first_ms = -1 if first_audio_at is None else int((first_audio_at - started_at) * 1000)
            cancel_stop_ms = (
                -1
                if self.cancel_requested_at is None
                else int((finished_at - self.cancel_requested_at) * 1000)
            )
            pocket_details = ""
            if not fallback_engine and self.engine == "pocket" and self.pocket_metrics:
                metrics = self.pocket_metrics
                pocket_details = (
                    f" pocketPlaybackSpeed={metrics.get('playback_speed', 1.0):.3f}"
                    f" pocketTargetBufferMs={int(metrics.get('target_buffer_sec', 0) * 1000)}"
                    f" pocketMinBufferMs={int((metrics.get('minimum_buffer_sec') or 0) * 1000)}"
                    f" pocketLowBufferEvents={metrics.get('low_buffer_events', 0)}"
                    f" pocketProduction={metrics.get('production_factor', 0):.3f}"
                    f" pocketSpeaker={self.pocket_active_speaker}"
                    f" pocketTemperature={metrics.get('temperature', self.pocket.temperature):.3f}"
                    f" pocketSampler={type(self.pocket).__name__}"
                    f" pocketLsdSteps={metrics.get('lsd_steps', self.pocket.lsd_steps)}"
                    f" pocketRequestedLsdSteps={metrics.get('requested_lsd_steps', self.pocket.lsd_steps)}"
                    f" pocketEosThreshold={metrics.get('eos_threshold', self.pocket.eos_threshold):.3f}"
                )
                if self.pocket_switch_metrics:
                    pocket_details += (
                        f" pocketSpeakerSwitchMs={self.pocket_switch_metrics['elapsed_ms']:.3f}"
                        f" pocketSpeakerCacheHit={self.pocket_switch_metrics['cache_hit']}"
                    )
            self.send({
                "event": "diagnostic",
                "request_id": request_id,
                "message": (
                    f"engine={fallback_engine or self.engine} "
                    f"modelEngine={message.get('model_engine', 'unknown')} "
                    f"chars={input_chars} "
                    f"chunks={chunk_count} queueMs={int((started_at - queued_at) * 1000)} "
                    f"firstAudioMs={first_ms} totalMs={int((finished_at - started_at) * 1000)} "
                    f"lookaheadWaitMs={lookahead_wait_ms} continuousAhead=True "
                    f"cancelStopMs={cancel_stop_ms}"
                    f"{pocket_details}"
                    + (f" {'fixedLetters' if self.fixed_digit_metrics.get('kind')=='letters' else 'fixedDigit'}={self.fixed_digit_metrics['digit']}"
                       f" {'fixedLetterSHA256' if self.fixed_digit_metrics.get('kind')=='letters' else 'fixedDigitSHA256'}={self.fixed_digit_metrics['sha256']}"
                       if self.fixed_digit_metrics else "")
                ),
            })
            self._write_test_capture(
                message,
                captured_pcm,
                started_at,
                first_audio_at,
                finished_at,
                event,
                chunk_count,
            )
            if self.active_request == request_id:
                self.active_request = None

    def _write_test_capture(
        self, message, pcm, started_at, first_audio_at, finished_at, event, chunk_count
    ):
        """Write opt-in test evidence; normal Sonata sessions never enter here."""
        capture_root = os.environ.get("SONATA_TEST_CAPTURE_DIR")
        if not capture_root:
            return
        try:
            root = Path(capture_root)
            root.mkdir(parents=True, exist_ok=True)
            request_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(message["request_id"]))
            stamp = time.strftime("%Y%m%d-%H%M%S")
            stem = f"{stamp}-{request_id}"
            wav_name = stem + ".wav"
            if pcm:
                with wave.open(os.fspath(root / wav_name), "wb") as output:
                    output.setnchannels(1)
                    output.setsampwidth(2)
                    output.setframerate(int(self.sample_rate))
                    output.writeframes(bytes(pcm))
            record = {
                "request_id": message["request_id"],
                "text": message.get("text", ""),
                "language": message.get("language"),
                "model_engine": message.get("model_engine"),
                "helper_engine": self.engine,
                "event": event,
                "chunks": chunk_count,
                "sample_rate": int(self.sample_rate),
                "audio_seconds": len(pcm) / float(max(1, int(self.sample_rate)) * 2),
                "first_audio_ms": (
                    -1 if first_audio_at is None else int((first_audio_at - started_at) * 1000)
                ),
                "total_ms": int((finished_at - started_at) * 1000),
                "wav": wav_name if pcm else None,
            }
            with (root / "manifest.jsonl").open("a", encoding="utf-8") as manifest:
                manifest.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            # Evidence capture must never be allowed to break speech.
            pass

    def _synthesize_espeak(self, message, emit_audio):
        extra = {}
        if "danish_name_profile" in message:
            from danish_letter_names import IDENTITY, REVISION, PROFILE, name_plan
            name_plan(message["text"], message.get("language"), message["danish_name_profile"])
            if self.engine != "sherpa" or self.sherpa_backend._voice_id != IDENTITY:
                raise ValueError("Danish name request does not own the selected model")
            profile = json.loads(Path(self.sherpa_backend._active_config_path).read_text("utf8"))
            if profile.get("model_revision") != REVISION or profile.get("catalog_id") != IDENTITY:
                raise ValueError("Danish name request model revision mismatch")
            extra["danish_name_profile"] = PROFILE
        espeak_module.synthesize(
            text=message["text"],
            language=message.get("language"),
            dll_path=message["espeak_dll"],
            data_parent=message["espeak_data_parent"],
            emit_audio=emit_audio,
            cancel_check=self.cancel_event.is_set,
            volume=message.get("volume", 100),
            silence_ms=message.get("silence_ms", 0),
            **extra,
        )
        return 1

    async def _synthesize_sherpa(self, message, emit_audio):
        text = message["text"]
        if not message.get("character_mode") and not self.cancel_event.is_set():
            text = self.sherpa_backend.prepare_japanese_request(text)
        chunks = _split_sherpa_text(text)
        generated_chunks = 0
        lookahead_wait_ms = 0
        for text in chunks:
            if self.cancel_event.is_set():
                break
            chunk_silence_ms = _sherpa_chunk_silence_ms(
                text,
                message.get("silence_ms"),
            )
            stream = self.sherpa_backend.speak(
                voice_id="active",
                text=text,
                rate=message.get("rate"),
                volume=message.get("volume"),
                pitch=message.get("pitch"),
                appended_silence_ms=chunk_silence_ms,
                streaming=True,
                cancel_event=self.cancel_event,
                parameters=message.get("parameters"),
            )
            async for result in stream:
                if self.cancel_event.is_set():
                    break
                emit_audio(result.wav_samples)
            generated_chunks += 1
            if self.cancel_event.is_set():
                break
            # Immediately generate the next small text chunk. Completed PCM
            # accumulates in NVDA's playback queue like an application-level
            # stream, while cancellation can leave at most this one small
            # inference call in progress. Trailing silence is reserved for
            # natural sentence endings. Mechanical 60-character splits and
            # NVDA line/request boundaries must not create artificial gaps.
        return generated_chunks, lookahead_wait_ms

    def _synthesize_tiny(self, message, emit_audio):
        generated = 0
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            pcm = self.tiny.generate(
                text,
                volume=message.get("volume", 100),
                length_scale=1.0,
            )
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_ito(self, message, emit_audio):
        generated = 0
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            for pcm in self.ito.generate(text, self.cancel_event):
                if self.cancel_event.is_set():
                    break
                emit_audio(pcm)
                generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_sanotts(self, message, emit_audio):
        generated = 0
        # sanoTTS voices have bounded phoneme buffers. Sonata's ordinary small
        # chunks also keep cancellation responsive and queue completed audio
        # ahead while the following chunk is generated.
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            pcm = self.sanotts.generate(text, volume=message.get("volume", 100))
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_optispeech(self, message, emit_audio):
        generated = 0
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            pcm = self.optispeech.generate(text)
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_glowtts(self, message, emit_audio):
        generated = 0
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            pcm = self.glowtts.generate(
                text,
                noise_scale=self.options.get("noise_scale"),
                length_scale=self.options.get("length_scale"),
            )
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_fastpitch(self, message, emit_audio):
        generated = 0
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            pcm = self.fastpitch.generate(
                text,
                speaker=self.options.get("speaker", 0),
            )
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_matcha_fused(self, message, emit_audio):
        generated = 0
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            pcm = self.matcha_fused.generate(
                text,
                speaker=self.options.get("speaker", 0),
                temperature=self.options.get("noise_scale"),
                length_scale=self.options.get("length_scale"),
            )
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_silero(self, message, emit_audio):
        generated = 0
        text = _prepare_silero_request(
            message["text"], self.silero.language,
            character_mode=bool(message.get("character_mode", False)),
        )
        chunks = _split_sherpa_text(text)
        # Reject an unsupported later chunk before emitting a misleading partial
        # request. The ordinary request-error handler keeps the helper alive.
        for text in chunks:
            if self.cancel_event.is_set():
                return generated
            self.silero.validate_text(text, speaker=self.options.get("speaker", 0))
        for text in chunks:
            if self.cancel_event.is_set():
                break
            pcm = self.silero.generate(text, speaker=self.options.get("speaker", 0))
            if self.cancel_event.is_set():
                break
            if pcm:
                emit_audio(pcm)
                generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_mixer_tts(self, message, emit_audio):
        generated = 0
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            pcm = self.mixer_tts.generate(text, speaker=self.options.get("speaker", 0))
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_nabra(self, message, emit_audio):
        generated = 0
        # Nabra's ONNX inference call cannot be interrupted once it starts.
        # Smaller Arabic chunks bound cancellation time while completed PCM
        # continues to queue ahead through the ordinary Sonata player.
        chunks = _split_sherpa_text(
            message["text"],
            first_target=12,
            first_maximum=24,
            later_target=24,
            later_maximum=30,
        )
        for text in chunks:
            if self.cancel_event.is_set():
                break
            pcm = self.nabra.generate(text)
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_kokoro_misaki(self, message, emit_audio):
        generated = 0
        selected = message.get("speaker")
        speaker = int(self.options.get("speaker", 0) if selected is None else selected)
        for text in _split_sherpa_text(message["text"]):
            if self.cancel_event.is_set():
                break
            rate = float(message.get("rate", 50))
            speed = 0.5 + rate / 100.0 if rate <= 50 else 1.0 + (rate - 50.0) / 50.0
            pcm = self.kokoro_misaki.generate(text, speed=speed, speaker=speaker)
            if self.cancel_event.is_set():
                break
            emit_audio(pcm)
            generated += 1
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(self.sample_rate * silence_ms / 1000.0) * 2))
        return generated

    def _synthesize_pocket(self, message, emit_audio):
        import numpy as np
        self.pocket_switch_metrics = None
        params = message.get("parameters") or {}
        if message.get('fixed_digit') is not None:
            return self._synthesize_fixed_digit(message, emit_audio)
        if getattr(self.pocket,'_africa_languages',()):
            from sonata_africa import PREFIX
            africa_code=str(params.get('africa_language',''))
            self.pocket.set_africa_language(PREFIX+africa_code)
            self.pocket.validate_text(message['text'])
            if params.get('africa_bank'):
                bank=Path(params['africa_bank']).resolve()
                library=(self.pocket.bundle_dir.parent/'languages'/africa_code/'voices').resolve()
                if not bank.is_relative_to(library) or bank.suffix.lower() not in ('.npy','.safetensors') or not bank.is_file():
                    raise ValueError('Africa speech bank does not belong to the requested language')
                speaker=int(message.get('speaker',0))
                if self.pocket_banks.get(speaker)!=str(bank):
                    self.pocket_banks={speaker:str(bank)}
                    self.pocket_active_speaker=None
        requested_speaker = message.get("speaker")
        if requested_speaker is not None:
            requested_speaker = int(requested_speaker)
            if requested_speaker not in self.pocket_banks:
                raise RuntimeError("PocketTTS requested speaker is unavailable")
            if requested_speaker != self.pocket_active_speaker:
                switch_started = time.perf_counter()
                cache_hit = self._pin_pocket_speaker(requested_speaker)
                self.pocket_switch_metrics = {
                    "elapsed_ms": (time.perf_counter() - switch_started) * 1000.0,
                    "cache_hit": cache_hit,
                }
            self.options["speaker"] = requested_speaker
        self.pocket.temperature = float(params.get("temperature", self.pocket.temperature))
        from sonata_pocket_parameters import internal_steps
        self.pocket.lsd_steps = (1 if getattr(self.pocket, '_africa_languages', ())
                                 else internal_steps(getattr(self.pocket, '_sonata_bundle', None)))
        configured_eos_threshold = float(
            params.get("eos_threshold", self.pocket.eos_threshold)
        )
        self.pocket.eos_threshold = configured_eos_threshold
        if self.pocket_active_voice is None:
            self._pin_pocket_speaker(self.options["speaker"])
        gain = max(0.0, min(2.0, float(message.get("volume", 100)) / 100.0))
        playback_speed = max(0.1, float(message.get("playback_speed", 1.0)))
        target_buffer_sec = min(1.2, 0.25 + 0.25 * playback_speed)
        max_chunk_frames = 1 if message.get("pocket_low_latency") else 4
        self.pocket_metrics = None
        if isinstance(self.pocket, pocket_rust_module.PocketTTSRust):
            # Distilled small models can reach EOS early on long clauses.
            # Keep punctuation/word order, including titles; Rust refines these
            # clauses with its actual tokenizer and configured token budget.
            chunks = []
            for clause in _small_pocket_clauses(message["text"]):
                chunks.extend(_split_pocket_text(clause, target=90, maximum=120, protect_titles=True))
        else:
            chunks = _split_pocket_text(message["text"])
        # Accepted English opening treatment,request-scoped before transport.
        # Deliberate appended silence and fixed/native-owned clips stay outside.
        opening = None
        if self.options.get('_pocket_opening_filter_trial', POCKET_OPENING_PRIVATE_BUILD) is True:
            try:
                from pocket_opening import trial_for
                opening = trial_for(self, self.pocket, emit_audio, enabled=True)
            except Exception:
                opening = None  # Detector setup failure keeps ordinary speech.
        output = opening.feed if opening is not None else emit_audio
        raw_trial = bytearray() if opening is not None and os.environ.get('SONATA_TEST_CAPTURE_DIR') else None
        def finish_opening(cancelled=False):
            nonlocal opening
            if opening is None:return
            opening.finish(cancelled)
            self.send({'event':'diagnostic','request_id':message['request_id'],
                'message':'pocketOpeningTrial='+json.dumps(opening.metrics,sort_keys=True)})
            if raw_trial is not None:
                self._write_test_capture(dict(message,request_id=str(message['request_id'])+'-raw-opening-trial'),
                    raw_trial,opening.started,None,time.perf_counter(),'private_raw_before_opening',len(chunks))
            opening = None
        for text in chunks:
            if self.cancel_event.is_set():
                finish_opening(True)
                return
            # A single character needs the less aggressive -2.0 threshold to
            # produce a complete sound. This is deliberately utterance-local:
            # never overwrite or retain a value different from the user's
            # configured threshold after this one character has finished.
            self.pocket.eos_threshold = (
                getattr(self.pocket, 'fixed_eos_threshold',
                        -2.0 if len(text.strip()) == 1 else configured_eos_threshold)
            )
            try:
                stream_options = {
                    "text": text,
                    "voice": self.pocket_active_voice,
                    "target_buffer_sec": target_buffer_sec,
                    "cancel_check": self.cancel_event.is_set,
                    "playback_speed": playback_speed,
                    "max_chunk_frames": max_chunk_frames,
                }
                if message.get('character_mode'):
                    from amharic_character_readings import helper_selected
                    if helper_selected(self.pocket):
                        stream_options['character_mode'] = True
                for audio in self.pocket.stream(**stream_options):
                    if self.cancel_event.is_set():
                        finish_opening(True)
                        return
                    pcm = np.clip(audio * gain, -1.0, 1.0)
                    pcm = (pcm * 32767).astype(np.int16).tobytes()
                    if raw_trial is not None:raw_trial.extend(pcm)
                    if opening is not None and opening.metrics['firstIncomingMs'] is None:
                        self.send({'event':'diagnostic','request_id':message['request_id'],
                            'message':'pocketOpeningTrialInput='+json.dumps({'samples':len(pcm)//2})})
                    output(pcm)
            except BaseException:
                finish_opening(True)
                raise
            finally:
                self.pocket.eos_threshold = configured_eos_threshold
                native_eos = (getattr(self.pocket, 'last_stream_metrics', None) or {}).get('native_eos')
                if native_eos is not None:
                    self.send({'event': 'diagnostic', 'request_id': message['request_id'],
                               'message': 'pocketNativeEOS=' + json.dumps(native_eos)})
            if self.cancel_event.is_set():
                finish_opening(True)
                return
            metrics = getattr(self.pocket, "last_stream_metrics", None)
            if metrics:
                self.pocket_metrics = dict(metrics)
        finish_opening(self.cancel_event.is_set())
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(24000 * silence_ms / 1000.0) * 2))
        return len(chunks)

    def _synthesize_fixed_digit(self, message, emit_audio):
        """Use ordinary request/PCM/end/cancel ownership, never another player."""
        import numpy as np
        params = message.get('parameters') or {}
        letter_request=isinstance(message['fixed_digit'],dict) and message['fixed_digit'].get('kind')=='letter_names'
        validator=fixed_letter_clips.validate_token if letter_request else fixed_digit_clips.validate_token
        value = validator(message['fixed_digit'], message['text'], params.get('africa_language'),
                          bool(getattr(self.pocket, '_africa_languages', ())))
        self.pocket_metrics = None
        if letter_request:
            library={unit:fixed_letter_clips.load_pcm(params['africa_language'],unit) for unit in set(value)}
            parts=[library[unit] for unit in value]
        elif type(value) is int:
            parts = [fixed_digit_clips.load_pcm(value)]
        else:
            # Validate/read every distinct clip before emitting any audio. A
            # missing late digit must not produce a misleading partial number.
            library = {v: fixed_digit_clips.load_digit_pcm(params['africa_language'], v) for v in set(value)}
            parts = [library[v] for v in value]
        digest = parts[0][1] if len(parts) == 1 else hashlib.sha256(''.join(p[1] for p in parts).encode('ascii')).hexdigest()
        self.fixed_digit_metrics = dict(digit=value if type(value) is int else ''.join(map(str,value)), sha256=digest,
                                       kind='letters' if letter_request else 'digits')
        gain = max(0.0, min(2.0, float(message.get('volume', 100)) / 100.0))
        count = 0
        for pcm, _ in parts:
            if gain != 1.0:
                samples = np.frombuffer(pcm, dtype='<i2').astype('float64') * gain
                pcm = np.clip(np.rint(samples), -32768, 32767).astype('<i2').tobytes()
            for offset in range(0, len(pcm), 960): #20ms; bounded cancellation points.
                if self.cancel_event.is_set():
                    return count
                emit_audio(pcm[offset:offset + 960])
                count += 1
        silence_ms = int(message.get('silence_ms') or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(24000 * silence_ms / 1000.0) * 2))
        return count

    def handle(self, message):
        command = message.get("command")
        request_id = message.get("request_id")
        if command == "ping":
            self.send({"event": "response", "request_id": request_id, "result": "test80"})
        elif command == "prepare_model":
            hint_epoch = int(message.get("hint_epoch", 0))
            if hint_epoch < self.client_prepare_epoch:
                result = {"accepted":False, "stale":True}
            else:
                self.client_prepare_epoch = hint_epoch
                result = self.prepare_model(message.get("load_command"), message.get("load_values", {}))
            self.send({"event":"response", "request_id":request_id, "result":result})
        elif command == "invalidate_preparation":
            self.client_prepare_epoch = max(self.client_prepare_epoch, int(message.get("hint_epoch", 0)))
            self.invalidate_preparation()
            self.send({"event":"response", "request_id":request_id, "result":True})
        elif command == "load_sherpa":
            result = self._switch_cached_model(command, message, self.load_sherpa)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_pocket":
            result = self._switch_cached_model(command, message, self.load_pocket)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "update_pocket_voices":
            result = self.update_pocket_voices(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_tiny":
            result = self._switch_cached_model(command, message, self.load_tiny)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_sanotts":
            result = self._switch_cached_model(command, message, self.load_sanotts)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_optispeech":
            result = self._switch_cached_model(command, message, self.load_optispeech)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_glowtts":
            result = self._switch_cached_model(command, message, self.load_glowtts)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_fastpitch":
            result = self._switch_cached_model(command, message, self.load_fastpitch)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_matcha_fused":
            result = self._switch_cached_model(command, message, self.load_matcha_fused)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_mixer_tts":
            result = self._switch_cached_model(command, message, self.load_mixer_tts)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_silero":
            result = self._switch_cached_model(command, message, self.load_silero)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_nabra":
            result = self._switch_cached_model(command, message, self.load_nabra)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_kokoro_misaki":
            result = self._switch_cached_model(command, message, self.load_kokoro_misaki)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_phoonnx":
            result = self._switch_cached_model(command, message, self.load_phoonnx)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_ito":
            result = self._switch_cached_model(command, message, self.load_ito)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "set_model_retention":
            result = self.set_model_retention(message.get("enabled"), message.get("count", 1))
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == 'configure_phonon_banks':
            from phonon_banks import discover,labels,BankError
            if (self.engine!='phoonnx' or getattr(self.phoonnx,'phonon',None) is None
                    or Path(message['config_path']).resolve().parent!=self.phoonnx.root.resolve()):
                raise BankError('Selected model is not the requested Phonon31M profile')
            rows=discover(message['bank_root']);native=self.phoonnx.phonon
            if rows!=native._banks or native._bank_root!=Path(message['bank_root']).absolute():
                if not self.stop_generation(wait=True):raise BankError('Previous Phonon speech is still stopping')
                with self.model_lock:native.configure_banks(message['bank_root'])
            result={'speakers':labels(native._banks)}
            self.send({'event':'response','request_id':request_id,'result':result})
        elif command == "set_options":
            result = self.set_options(message["values"])
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "speak":
            self.schedule_speech(message)
        elif command == "cancel":
            self.cancel_speech(message.get("speech_id"))
            self.send({"event": "response", "request_id": request_id, "result": True})
        elif command == "shutdown":
            self.invalidate_preparation(closing=True)
            self.stop_generation(wait=True)
            self._close_all_models()
            self.sherpa_backend.terminate()
            self.send({"event": "response", "request_id": request_id, "result": True})
            return False
        return True

    def run(self):
        command_listener = Listener(self.command_pipe, family="AF_PIPE", authkey=self.authkey)
        event_listener = Listener(self.event_pipe, family="AF_PIPE", authkey=self.authkey)
        self.command = command_listener.accept()
        self.events = event_listener.accept()
        from speech_runtime import runtime_info
        self.send({"event": "ready", "runtime": runtime_info})
        try:
            while True:
                try:
                    message = self.command.recv()
                    if not self.handle(message):
                        break
                except EOFError:
                    break
                except Exception as error:
                    self.send({
                        "event": "error", "request_id": message.get("request_id") if "message" in locals() else None,
                        "error": str(error), "traceback": traceback.format_exc(),
                    })
        finally:
            self.invalidate_preparation(closing=True)
            self.stop_generation(wait=True)
            self._close_all_models()
            self.sherpa_backend.terminate()

if __name__ == "__main__":
    ModelHost(sys.argv[1], sys.argv[2], bytes.fromhex(sys.argv[3])).run()
