"""Persistent out-of-process model host for Sonata.

This file deliberately imports no NVDA modules.  It owns every neural model
and sends signed 16-bit mono PCM back to the NVDA-side client.
"""
import asyncio
import importlib.util
import json
import os
import re
import sys
import threading
import time
import traceback
import wave
from multiprocessing.connection import Listener
from pathlib import Path

BASE = Path(__file__).resolve().parent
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
pocket_module = _load_module("sonata_helper_pocket", BASE / "pocket_native_engine.py")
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
phoonnx_module = _load_module("sonata_helper_phoonnx", BASE / "phoonnx_engine.py")
sanotts_module = _load_module("sonata_helper_sanotts", BASE / "sanotts_engine.py")
espeak_module = _load_module(
    "sonata_helper_espeak",
    BASE / "espeak_fallback_engine.py",
)

_BOUNDARY_RE = re.compile(r"(?<=[.!?…;:,])\s+")
def _split_pocket_text(text, target=180, maximum=220):
    text = " ".join(str(text).split())
    if not text:
        return []
    if len(text) <= maximum:
        return [text]
    spans = []
    for span in _BOUNDARY_RE.split(text):
        while len(span) > maximum:
            cut = span.rfind(" ", 0, maximum + 1)
            if cut < 1:
                cut = maximum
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
                cut = piece.rfind(" ", 0, first_maximum + 1)
                if cut < 1:
                    cut = first_maximum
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


class ModelHost:
    def __init__(self, command_pipe, event_pipe, authkey):
        self.command_pipe = command_pipe
        self.event_pipe = event_pipe
        self.authkey = authkey
        self.command = None
        self.events = None
        self.send_lock = threading.Lock()
        self.model_lock = threading.RLock()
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
        self.phoonnx = None
        self.sanotts = None
        self.sample_rate = 24000
        self.pocket_metrics = None
        self.pocket_banks = {}
        # Keep the selected Pocket bank as non-evictable model state.  The
        # ordinary voice cache may be cleared or evicted; active speech must
        # not return to disk until the speaker changes or Pocket unloads.
        self.pocket_active_voice = None
        self.options = {
            "speaker": 0, "length_scale": 1.0,
            "noise_scale": 0.667, "noise_w": 0.8,
        }

    def send(self, message):
        with self.send_lock:
            self.events.send(message)

    def stop_generation(self, wait=False):
        if not self.cancel_event.is_set():
            self.cancel_requested_at = time.perf_counter()
        self.cancel_event.set()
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

    def _release_matcha_fused(self):
        if self.matcha_fused:
            self.matcha_fused.close()
            self.matcha_fused = None
        if self.mixer_tts:
            self.mixer_tts.close()
            self.mixer_tts = None
        if self.nabra:
            self.nabra.close()
            self.nabra = None
        if self.phoonnx:
            self.phoonnx.close()
            self.phoonnx = None
        if self.sanotts:
            self.sanotts.close()
            self.sanotts = None

    def load_sherpa(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            info = sherpa.ensure_voice(message["config_path"]).result()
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

    def load_sanotts(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.sanotts = sanotts_module.SanoTTSEngine(config_path)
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
            self._release_matcha_fused()
            config_path = Path(message["config_path"])
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.phoonnx = phoonnx_module.PhoonnxEngine(config_path)
            self.pocket = None
            self.pocket_active_voice = None
            self.tiny = self.optispeech = self.glowtts = self.fastpitch = None
            self.engine = "phoonnx"
            self.sample_rate = self.phoonnx.sample_rate
            self.options.update({"speaker": 0})
            return {
                "voice_id": config.get("id", config_path.parent.name),
                "supports_streaming_output": False,
                "sample_rate": self.sample_rate,
                "speakers": {0: "Default speaker"},
                "options": dict(self.options),
            }

    def load_pocket(self, message):
        if not self.stop_generation(wait=True):
            raise RuntimeError("The previous Sonata utterance is still stopping")
        with self.model_lock:
            self._release_matcha_fused()
            model_dir = Path(message["model_dir"])
            parameters = message["parameters"]
            if (model_dir / "bundle.json").is_file():
                self.pocket = pocket_module.PocketTTSOnnx(
                    models_dir=model_dir,
                    language=message.get("bundle", "english_2026-04"),
                    tokenizer_path=message.get("tokenizer_path"),
                    precision="int8",
                    temperature=float(parameters["temperature"]),
                    lsd_steps=int(parameters["lsd_steps"]),
                    eos_threshold=float(parameters["eos_threshold"]),
                )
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
            self.pocket_banks = banks
            # A cloned voice may replace an existing file at the same path.
            # Discard cached embeddings so its new contents take effect now.
            cache = getattr(self.pocket, "_voice_cache", None)
            if cache is not None:
                cache.clear()
            state_cache = getattr(self.pocket, "_voice_state_cache", None)
            if state_cache is not None:
                state_cache.clear()
            self.options["speaker"] = speaker
            self._pin_pocket_speaker(speaker)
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
        if hasattr(self.pocket, "prepare_voice_state"):
            self.pocket_active_voice = self.pocket.prepare_voice_state(bank)
        else:
            embeddings = self.pocket._get_voice_embeddings(bank)
            self.pocket_active_voice = np.array(embeddings, copy=True)

    def set_options(self, values):
        if (
            self.engine == "pocket"
            and values.get("speaker") is not None
            and int(values["speaker"]) != int(self.options.get("speaker", 0))
        ):
            self._pin_pocket_speaker(values["speaker"])
        self.options.update({k: v for k, v in values.items() if v is not None})
        if self.engine == "sherpa":
            sherpa.set_synth_options("active", **values).result()
        return dict(self.options)

    def synthesize(self, message):
        request_id = message["request_id"]
        started_at = time.perf_counter()
        first_audio_at = None
        chunk_count = 0
        lookahead_wait_ms = 0
        captured_pcm = bytearray()
        event = "error"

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
            elif self.engine == "nabra":
                chunk_count = self._synthesize_nabra(message, emit_audio)
            elif self.engine == "phoonnx":
                chunk_count = 0
                for pcm in self.phoonnx.stream(message["text"], self.cancel_event.is_set):
                    if self.cancel_event.is_set():
                        break
                    emit_audio(pcm)
                    chunk_count += 1
            else:
                raise RuntimeError("No Sonata model is loaded")
            event = "cancelled" if self.cancel_event.is_set() else "audio_end"
            self.send({"event": event, "request_id": request_id})
        except Exception as error:
            self.send({
                "event": "error", "request_id": request_id,
                "error": str(error), "traceback": traceback.format_exc(),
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
                )
            self.send({
                "event": "diagnostic",
                "request_id": request_id,
                "message": (
                    f"engine={fallback_engine or self.engine} "
                    f"modelEngine={message.get('model_engine', 'unknown')} "
                    f"chars={len(message.get('text', ''))} "
                    f"chunks={chunk_count} queueMs={int((started_at - queued_at) * 1000)} "
                    f"firstAudioMs={first_ms} totalMs={int((finished_at - started_at) * 1000)} "
                    f"lookaheadWaitMs={lookahead_wait_ms} continuousAhead=True "
                    f"cancelStopMs={cancel_stop_ms}"
                    f"{pocket_details}"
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
        espeak_module.synthesize(
            text=message["text"],
            language=message.get("language"),
            dll_path=message["espeak_dll"],
            data_parent=message["espeak_data_parent"],
            emit_audio=emit_audio,
            cancel_check=self.cancel_event.is_set,
            volume=message.get("volume", 100),
            silence_ms=message.get("silence_ms", 0),
        )
        return 1

    async def _synthesize_sherpa(self, message, emit_audio):
        chunks = _split_sherpa_text(message["text"])
        generated_chunks = 0
        lookahead_wait_ms = 0
        for text in chunks:
            if self.cancel_event.is_set():
                break
            chunk_silence_ms = _sherpa_chunk_silence_ms(
                text,
                message.get("silence_ms"),
            )
            stream = sherpa.speak(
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

    def _synthesize_pocket(self, message, emit_audio):
        import numpy as np
        params = message.get("parameters") or {}
        self.pocket.temperature = float(params.get("temperature", self.pocket.temperature))
        self.pocket.lsd_steps = int(params.get("lsd_steps", self.pocket.lsd_steps))
        configured_eos_threshold = float(
            params.get("eos_threshold", self.pocket.eos_threshold)
        )
        self.pocket.eos_threshold = configured_eos_threshold
        if self.pocket_active_voice is None:
            self._pin_pocket_speaker(self.options["speaker"])
        gain = max(0.0, min(2.0, float(message.get("volume", 100)) / 100.0))
        playback_speed = max(0.1, float(message.get("playback_speed", 1.0)))
        target_buffer_sec = min(1.2, 0.25 + 0.25 * playback_speed)
        self.pocket_metrics = None
        chunks = _split_pocket_text(message["text"])
        for text in chunks:
            if self.cancel_event.is_set():
                return
            # A single character needs the less aggressive -2.0 threshold to
            # produce a complete sound. This is deliberately utterance-local:
            # never overwrite or retain a value different from the user's
            # configured threshold after this one character has finished.
            self.pocket.eos_threshold = (
                -2.0 if len(text.strip()) == 1 else configured_eos_threshold
            )
            try:
                stream_options = {
                    "text": text,
                    "voice": self.pocket_active_voice,
                    "target_buffer_sec": target_buffer_sec,
                    "cancel_check": self.cancel_event.is_set,
                    "playback_speed": playback_speed,
                }
                for audio in self.pocket.stream(**stream_options):
                    if self.cancel_event.is_set():
                        return
                    pcm = np.clip(audio * gain, -1.0, 1.0)
                    emit_audio((pcm * 32767).astype(np.int16).tobytes())
            finally:
                self.pocket.eos_threshold = configured_eos_threshold
            if self.cancel_event.is_set():
                return
            metrics = getattr(self.pocket, "last_stream_metrics", None)
            if metrics:
                self.pocket_metrics = dict(metrics)
        silence_ms = int(message.get("silence_ms") or 0)
        if silence_ms and not self.cancel_event.is_set():
            emit_audio(bytes(int(24000 * silence_ms / 1000.0) * 2))
        return len(chunks)

    def handle(self, message):
        command = message.get("command")
        request_id = message.get("request_id")
        if command == "ping":
            self.send({"event": "response", "request_id": request_id, "result": "test80"})
        elif command == "load_sherpa":
            result = self.load_sherpa(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_pocket":
            result = self.load_pocket(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "update_pocket_voices":
            result = self.update_pocket_voices(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_tiny":
            result = self.load_tiny(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_sanotts":
            result = self.load_sanotts(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_optispeech":
            result = self.load_optispeech(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_glowtts":
            result = self.load_glowtts(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_fastpitch":
            result = self.load_fastpitch(message)
        elif command == "load_matcha_fused":
            result = self.load_matcha_fused(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_mixer_tts":
            result = self.load_mixer_tts(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_nabra":
            result = self.load_nabra(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "load_phoonnx":
            result = self.load_phoonnx(message)
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "set_options":
            result = self.set_options(message["values"])
            self.send({"event": "response", "request_id": request_id, "result": result})
        elif command == "speak":
            self.schedule_speech(message)
        elif command == "cancel":
            self.cancel_speech(message.get("speech_id"))
            self.send({"event": "response", "request_id": request_id, "result": True})
        elif command == "shutdown":
            self.stop_generation(wait=True)
            sherpa.terminate()
            self.send({"event": "response", "request_id": request_id, "result": True})
            return False
        return True

    def run(self):
        command_listener = Listener(self.command_pipe, family="AF_PIPE", authkey=self.authkey)
        event_listener = Listener(self.event_pipe, family="AF_PIPE", authkey=self.authkey)
        self.command = command_listener.accept()
        self.events = event_listener.accept()
        self.send({"event": "ready"})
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
            self.stop_generation(wait=True)
            sherpa.terminate()

if __name__ == "__main__":
    ModelHost(sys.argv[1], sys.argv[2], bytes.fromhex(sys.argv[3])).run()
