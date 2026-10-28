"""NVDA-side client for the persistent Sonata model host."""
import atexit
import asyncio
import importlib
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace


def _ensure_nvda_client_runtime():
    """Use NVDA's stdlib when complete, otherwise enable our 3.13 fallback.

    NVDA 2026.2 includes ``secrets`` and ``multiprocessing``.  NVDA 2026.1
    does not consistently ship them, although this client needs
    ``multiprocessing.connection`` before the external helper can start.
    Keep newer NVDA builds on their own runtime and expose the add-on copy
    only after a required import actually fails.
    """
    required = ("secrets", "multiprocessing.connection")
    try:
        for module_name in required:
            importlib.import_module(module_name)
        return
    except ImportError:
        pass

    addon_root = Path(__file__).resolve().parents[2]
    fallback = os.fspath(addon_root / "libs")
    if fallback not in sys.path:
        sys.path.insert(0, fallback)

    # A failed multiprocessing import can leave part of the package cached.
    # Remove only that failed family before retrying from the add-on fallback.
    for module_name in tuple(sys.modules):
        if module_name == "multiprocessing" or module_name.startswith("multiprocessing."):
            sys.modules.pop(module_name, None)
    importlib.invalidate_caches()
    for module_name in required:
        importlib.import_module(module_name)


_ensure_nvda_client_runtime()

import secrets
from multiprocessing.connection import Client

try:
    from logHandler import log
except ImportError:
    log = None

BASE = Path(__file__).resolve().parent
ADDON_ROOT = BASE.parents[1]
PYTHONW = ADDON_ROOT / "speechRuntime" / "pythonw.exe"
HELPER = BASE / "speech_helper.py"

_lock = threading.RLock()
_send_lock = threading.Lock()
_load_lock = threading.RLock()
_process = None
_command = None
_events = None
_reader = None
_pending = {}
_streams = {}
_stream_budgets = {}
_inflight_speech = set()
_counter = 0
_active_config_path = None
_active_load = None
_active_voice_info = None
_helper_generation = 0
_model_generation = -1
_current_speech_id = None
_opts = SimpleNamespace(speaker=0, length_scale=1.0, noise_scale=0.667, noise_w=0.8)


class SpeechRequestError(RuntimeError):
    """A terminal per-request failure; subsequent queued tasks may continue."""


class EspeakRequestError(SpeechRequestError):
    """The independent fallback ended with an error."""


class TextBoundaryRequestError(SpeechRequestError):
    """No complete lexical unit fits this model's bounded input window."""


class SileroRequestError(SpeechRequestError):
    """The helper ended this Silero request; subsequent requests may continue."""


class HelperDisconnectedError(RuntimeError):
    """A transport failure; the next utterance restores its selected model."""


class UnsupportedSileroInputError(SileroRequestError):
    """The request could not be represented with sourced, supported words."""


def _model_retention_values():
    try:
        import json
        import globalVars
        path = Path(globalVars.appArgs.configPath) / "sonataSherpaVoices" / "model-retention.json"
        values = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return bool(values.get("enabled", False)), max(1, min(16, int(values.get("count", 1))))
    except Exception:
        return False, 1


def configure_model_retention(enabled=None, count=None):
    if enabled is None or count is None:
        enabled, count = _model_retention_values()
    return _request("set_model_retention", enabled=bool(enabled), count=int(count))
_preparation_epoch = 0


def preparation_epoch():
    return _preparation_epoch


def invalidate_preparation():
    """Drop stale hints without starting a helper or blocking NVDA's cancel."""
    global _preparation_epoch
    _preparation_epoch += 1
    if _command is not None:
        try:
            _send({"command":"invalidate_preparation", "request_id":_next_id(), "hint_epoch":_preparation_epoch})
        except (EOFError, OSError, RuntimeError):
            pass


_shutdown = False

def _future(value=None, error=None):
    result = Future()
    result.set_exception(error) if error else result.set_result(value)
    return result

def _next_id():
    global _counter
    with _lock:
        _counter += 1
        return _counter

def _send(message):
    with _send_lock:
        if _command is None:
            raise RuntimeError("Sonata speech helper is not connected")
        _command.send(message)

def _connect(address, authkey, deadline):
    while time.monotonic() < deadline:
        try:
            return Client(address, family="AF_PIPE", authkey=authkey)
        except (FileNotFoundError, ConnectionRefusedError, OSError):
            time.sleep(0.05)
    raise RuntimeError("Timed out connecting to the Sonata speech helper")

def _put_stream(stream, item):
    if stream is None:
        return
    loop, events = stream
    try:
        loop.call_soon_threadsafe(events.put_nowait, item)
    except RuntimeError:
        # The owning speech task and its event loop have already closed.
        pass

def _reader_main(generation):
    global _command, _events, _model_generation
    try:
        while True:
            message = _events.recv()
            request_id = message.get("request_id")
            event = message.get("event")
            if event == "response":
                waiter = _pending.get(request_id)
                if waiter:
                    waiter.put((True, message.get("result")))
            elif event == "error":
                with _lock:
                    _inflight_speech.discard(request_id)
                error_type = (UnsupportedSileroInputError
                              if message.get("error_code") == "unsupported_silero_input"
                              else SileroRequestError if message.get("error_code") == "silero_request_error"
                              else EspeakRequestError if message.get("error_code") == "espeak_request_error"
                              else TextBoundaryRequestError if message.get("error_code") == "text_boundary_error"
                              else RuntimeError)
                error = error_type(message.get("error", "Sonata helper error"))
                if isinstance(error, SpeechRequestError):
                    error.partial_audio = bool(message.get("partial_audio"))
                    error.unsupported_codepoints = tuple(code for code in message.get("unsupported_codepoints", ()) if isinstance(code, int) and 0 <= code <= 0x10FFFF)
                stream = _streams.get(request_id)
                if stream:
                    _put_stream(stream, (False, error))
                else:
                    target = _pending.get(request_id)
                    if target:
                        target.put((False, error))
            elif event in ("audio", "audio_end", "cancelled"):
                budget = _stream_budgets.get(request_id)
                if event == "audio" and budget is not None:
                    exceeded = budget.exceeded
                    if not budget.accept(len(message.get("pcm", b""))):
                        if not exceeded:
                            _put_stream(_streams.get(request_id), (False, RuntimeError("Future speech PCM budget exceeded")))
                            try:
                                _send({"command": "cancel", "request_id": _next_id(), "speech_id": request_id})
                            except (EOFError, OSError, RuntimeError):
                                # The stream already has its terminal budget
                                # error. Let normal disconnect handling recover.
                                pass
                        continue
                if event in ("audio_end", "cancelled"):
                    with _lock:
                        _inflight_speech.discard(request_id)
                _put_stream(_streams.get(request_id), (True, message))
            elif event == "diagnostic" and log is not None:
                log.debug("Sonata helper timing: " + message.get("message", ""))
            elif event == "model_prepared" and log is not None:
                log.debug("Sonata model preparation: %s", message)
    except (EOFError, OSError):
        if generation != _helper_generation:
            return
        # The replacement process starts with no model.  Invalidate the cache
        # before making the new connection visible to synthesis callers.
        _model_generation = -1
        error = HelperDisconnectedError("Sonata speech helper stopped unexpectedly")
        for target in list(_pending.values()):
            target.put((False, error))
        for stream in list(_streams.values()):
            _put_stream(stream, (False, error))
        with _lock:
            _inflight_speech.clear()
        _command = None
        _events = None
        # Recovery is deliberately synchronous on the next request.  Starting
        # it here allowed several failed utterances to launch competing helper
        # generations and permanently strand the driver on a dead connection.

def _start():
    global _process, _command, _events, _reader, _helper_generation
    if not PYTHONW.is_file():
        raise RuntimeError("The Sonata speech helper runtime is missing")
    token = uuid.uuid4().hex
    command_pipe = rf"\\.\pipe\sonata-command-{token}"
    event_pipe = rf"\\.\pipe\sonata-events-{token}"
    authkey = secrets.token_bytes(32)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    helper_env = os.environ.copy()
    helper_env["PYTHONUTF8"] = "1"
    helper_env["PYTHONIOENCODING"] = "utf-8"
    _process = subprocess.Popen(
        [os.fspath(PYTHONW), os.fspath(HELPER), command_pipe, event_pipe, authkey.hex()],
        cwd=os.fspath(BASE), startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW,
        env=helper_env,
    )
    deadline = time.monotonic() + 15
    _command = _connect(command_pipe, authkey, deadline)
    _events = _connect(event_pipe, authkey, deadline)
    ready = _events.recv()
    if ready.get("event") != "ready":
        raise RuntimeError("Sonata speech helper did not become ready")
    _helper_generation += 1
    generation = _helper_generation
    _reader = threading.Thread(
        target=_reader_main,
        args=(generation,),
        name="SonataHelperEvents",
        daemon=True,
    )
    _reader.start()

def _ensure_started():
    with _lock:
        if _process is not None and _process.poll() is None and _command is not None:
            return
        _start()

def _request(command, timeout=30, **values):
    _ensure_started()
    request_id = _next_id()
    waiter = queue.Queue()
    _pending[request_id] = waiter
    try:
        _send({"command": command, "request_id": request_id, **values})
        ok, result = waiter.get(timeout=timeout)
        if not ok:
            raise result
        return result
    finally:
        _pending.pop(request_id, None)

def _arm_hard_cancel(speech_id):
    """Restart only when a cancelled inference ignored its token completely."""
    def hard_cancel_if_stuck():
        time.sleep(5.0)
        with _lock:
            stuck = speech_id in _inflight_speech
            process = _process
        if stuck and process and process.poll() is None:
            process.kill()

    threading.Thread(
        target=hard_cancel_if_stuck,
        name="SonataHardCancel",
        daemon=True,
    ).start()

def _ensure_model_ready():
    """Ensure the current helper generation has the selected model loaded."""
    global _active_voice_info, _model_generation
    _ensure_started()
    with _load_lock:
        if _model_generation == _helper_generation:
            return
        if not _active_load:
            raise RuntimeError("No Sonata voice has been selected")
        command, values = _active_load
        _active_voice_info = _voice_info(_request(command, timeout=120, **values))
        _request("set_options", values=vars(_opts))
        _model_generation = _helper_generation

def initialize():
    global _shutdown
    _shutdown = False
    try:
        _ensure_started()
        return _future(True)
    except Exception as error:
        return _future(error=error)

def check_grpc_server(timeout=15):
    try:
        return _future("Sonata persistent external model host " + str(_request("ping", timeout=timeout)))
    except Exception as error:
        return _future(error=error)

def _voice_info(result):
    options = result["options"]
    for key, value in options.items():
        setattr(_opts, key, value)
    return SimpleNamespace(
        voice_id=result["voice_id"],
        supports_streaming_output=result["supports_streaming_output"],
        synth_options=SimpleNamespace(**options),
        audio=SimpleNamespace(sample_rate=result["sample_rate"]),
        speakers={int(k): v for k, v in result["speakers"].items()},
    )

def ensure_voice(config_path, _prepare=False, _hint_epoch=None):
    global _active_config_path, _active_load, _active_voice_info, _model_generation
    hint_epoch = _preparation_epoch if _hint_epoch is None else _hint_epoch
    if _prepare and (_command is None or hint_epoch != _preparation_epoch or not _model_retention_values()[0]):
        return _future(False)
    normalized = os.path.normcase(os.path.abspath(os.fspath(config_path)))
    if (
        normalized == _active_config_path
        and _active_voice_info is not None
        and _process is not None
        and _process.poll() is None
        and _command is not None
        and _model_generation == _helper_generation
    ):
        return _future(False if _prepare else _active_voice_info)
    try:
        with _load_lock:
            configure_model_retention()
            if (
                normalized == _active_config_path
                and _active_voice_info is not None
                and _model_generation == _helper_generation
            ):
                return _future(False if _prepare else _active_voice_info)
            values = {"config_path": os.fspath(config_path)}
            try:
                import json
                engine = json.loads(
                    open(config_path, "r", encoding="utf-8").read()
                ).get("engine")
            except Exception:
                engine = None
            if engine == "tinytts":
                command = "load_tiny"
            elif engine == "sanotts":
                import globalVars
                nvda_synth_dir = Path(globalVars.appDir) / "synthDrivers"
                values.update({
                    "espeak_dll": os.fspath(nvda_synth_dir / "espeak.dll"),
                    "espeak_data_parent": os.fspath(nvda_synth_dir),
                })
                command = "load_sanotts"
            elif engine == "fastpitch":
                command = "load_fastpitch"
            elif engine == "kokoro_misaki":
                command = "load_kokoro_misaki"
            elif engine == "silero":
                command = "load_silero"
            elif engine in ("optispeech", "glowtts", "matcha_fused", "mixer_tts", "nabra"):
                import globalVars
                config = json.loads(open(config_path, "r", encoding="utf-8").read())
                needs_espeak = engine in ("optispeech", "matcha_fused", "mixer_tts", "nabra")
                if engine == "matcha_fused" and config.get("phoneme_type") in (
                    "cotovia",
                    "graphemes",
                ):
                    needs_espeak = False
                if engine == "mixer_tts" and config.get("pipeline") == "arabic_split":
                    # Arabic Mixer-TTS uses the bundled Arabic diacritizer and
                    # Mantoq frontend, not NVDA's eSpeak phonemizer.
                    needs_espeak = False
                if engine == "glowtts":
                    model_config_path = (
                        Path(config_path).parent
                        / config.get("model_config", "config.json")
                    )
                    model_config = json.loads(
                        model_config_path.read_text(encoding="utf-8")
                    )
                    needs_espeak = (
                        str(model_config.get("phoneme_type") or "").casefold()
                        == "espeak"
                    )
                if needs_espeak:
                    nvda_synth_dir = Path(globalVars.appDir) / "synthDrivers"
                    data_dir = Path(config_path).parent / config["data_dir"]
                    espeak_dll = nvda_synth_dir / "espeak.dll"
                    if not espeak_dll.is_file():
                        raise RuntimeError("NVDA's eSpeak engine is unavailable")
                    if not data_dir.resolve().is_dir():
                        raise RuntimeError("The model's shared eSpeak data is unavailable")
                    values.update({
                        "espeak_dll": os.fspath(espeak_dll),
                        "espeak_data_parent": os.fspath(data_dir.resolve().parent),
                    })
                command = "load_" + engine
            elif engine == "phoonnx":
                import globalVars
                values["espeak_data_parent"] = os.fspath(Path(globalVars.appDir) / "synthDrivers")
                command = "load_phoonnx"
            elif engine == "ito":
                import globalVars
                nvda_synth_dir = Path(globalVars.appDir) / "synthDrivers"
                values.update({
                    "espeak_data_parent": os.fspath(nvda_synth_dir),
                })
                command = "load_ito"
            else:
                command = "load_sherpa"
            if _prepare:
                if hint_epoch != _preparation_epoch:return _future(False)
                return _future(_request("prepare_model", load_command=command, load_values=values, hint_epoch=hint_epoch))
            # The helper may detach the previous engine before a replacement
            # fails or times out. Invalidate before sending, for every failure
            # type, while retaining the old descriptor for explicit recovery.
            _model_generation = -1
            try:
                result = _request(command, timeout=90, **values)
            except RuntimeError as error:
                # A failed helper load may already have released its previous
                # engine. Keep the old descriptor, but force a real restoration.
                _model_generation = -1
                if "stopped unexpectedly" not in str(error):
                    raise
                result = _request(command, timeout=90, **values)
            _active_config_path = normalized
            _active_load = (command, values)
            _active_voice_info = _voice_info(result)
            _model_generation = _helper_generation
        return _future(_active_voice_info)
    except Exception as error:
        return _future(error=error)

def load_pocket_voice(voice_id, model_dir, tokenizer_path, banks, speakers, parameters, sample_rate=24000, speaker=0, bundle=None, runtime="cpp", _prepare=False, _hint_epoch=None):
    global _active_config_path, _active_load, _active_voice_info, _model_generation
    hint_epoch = _preparation_epoch if _hint_epoch is None else _hint_epoch
    if _prepare and (_command is None or hint_epoch != _preparation_epoch or not _model_retention_values()[0]):
        return _future(False)
    active_key = "pocket:" + voice_id
    if (
        active_key == _active_config_path
        and _active_voice_info is not None
        and _process is not None
        and _process.poll() is None
        and _command is not None
        and _model_generation == _helper_generation
    ):
        return _future(False if _prepare else _active_voice_info)
    try:
        with _load_lock:
            configure_model_retention()
            if (
                active_key == _active_config_path
                and _active_voice_info is not None
                and _model_generation == _helper_generation
            ):
                return _future(False if _prepare else _active_voice_info)
            values = {
                "voice_id": voice_id, "model_dir": os.fspath(model_dir),
                "tokenizer_path": os.fspath(tokenizer_path),
                "banks": {int(k): os.fspath(v) for k, v in banks.items()},
                "speakers": speakers, "parameters": parameters,
                "sample_rate": sample_rate, "speaker": speaker, "bundle": bundle,
                "runtime": runtime,
            }
            if _prepare:
                if hint_epoch != _preparation_epoch:return _future(False)
                return _future(_request("prepare_model", load_command="load_pocket", load_values=values, hint_epoch=hint_epoch))
            _model_generation = -1
            try:
                result = _request("load_pocket", timeout=120, **values)
            except RuntimeError as error:
                if "stopped unexpectedly" not in str(error):
                    raise
                result = _request("load_pocket", timeout=120, **values)
            _active_config_path = active_key
            _active_load = ("load_pocket", values)
            _active_voice_info = _voice_info(result)
            _model_generation = _helper_generation
        return _future(_active_voice_info)
    except Exception as error:
        return _future(error=error)

def update_pocket_voices(voice_id, banks, speakers, speaker=0):
    """Refresh Pocket banks in the live helper and its restart recovery state."""
    global _active_load, _active_voice_info
    try:
        with _load_lock:
            _ensure_model_ready()
            values = {
                "voice_id": voice_id,
                "banks": {int(k): os.fspath(v) for k, v in banks.items()},
                "speakers": {int(k): v for k, v in speakers.items()},
                "speaker": int(speaker),
            }
            result = _request("update_pocket_voices", timeout=30, **values)
            if _active_load and _active_load[0] == "load_pocket":
                load_values = dict(_active_load[1])
                load_values.update({
                    "banks": dict(values["banks"]),
                    "speakers": dict(values["speakers"]),
                    "speaker": int(result["options"]["speaker"]),
                })
                _active_load = ("load_pocket", load_values)
            _active_voice_info = _voice_info(result)
            return _future(_active_voice_info)
    except Exception as error:
        return _future(error=error)

def is_active(config_path):
    return _active_config_path == os.path.normcase(os.path.abspath(os.fspath(config_path)))

def get_synth_options(voice_id):
    return _future(_opts)

def set_synth_options(voice_id, speaker=None, length_scale=None, noise_scale=None, noise_w=None):
    global _active_voice_info
    values = {
        "speaker": speaker, "length_scale": length_scale,
        "noise_scale": noise_scale, "noise_w": noise_w,
    }
    try:
        _ensure_model_ready()
        result = _request("set_options", values=values)
        for key, value in result.items():
            setattr(_opts, key, value)
            # Match test75's in-process cache. SonataVoice.load() reads these
            # values on every utterance; leaving the original default here
            # silently reset Kokoro to speaker zero before synthesis.
            if _active_voice_info is not None:
                setattr(_active_voice_info.synth_options, key, value)
        return _future(_opts)
    except Exception as error:
        return _future(error=error)

async def speak(
    voice_id,
    text,
    rate=None,
    volume=None,
    pitch=None,
    appended_silence_ms=None,
    streaming=False,
    parameters=None,
    playback_speed=1.0,
    model_engine=None,
    speaker=None,
    pocket_low_latency=False,
    character_mode=False,
):
    global _current_speech_id
    # A helper may have been replaced after the voice object's load call.
    # Restore its model and options before submitting this utterance.
    _ensure_model_ready()
    request_id = _next_id()
    loop = asyncio.get_running_loop()
    events = asyncio.Queue()
    _streams[request_id] = (loop, events)
    try:
        from .speech_ahead import current_budget
        budget = current_budget()
    except ImportError:
        budget = None
    if budget is not None:
        _stream_budgets[request_id] = budget
    _current_speech_id = request_id
    with _lock:
        _inflight_speech.add(request_id)
    try:
        _send({
            "command": "speak", "request_id": request_id, "text": text,
            "rate": rate, "volume": volume, "pitch": pitch,
            "silence_ms": appended_silence_ms, "parameters": parameters,
            "playback_speed": playback_speed, "model_engine": model_engine,
            # Carry the Pocket speaker with the utterance. Relying only on the
            # helper's mutable global option allowed the UI selection and the
            # bank used for speech to drift apart during rapid setting changes.
            "speaker": speaker,
            "pocket_low_latency": bool(pocket_low_latency),
            "character_mode": bool(character_mode),
        })
    except Exception:
        with _lock:
            _inflight_speech.discard(request_id)
        _streams.pop(request_id, None)
        _stream_budgets.pop(request_id, None)
        raise
    completed = False
    try:
        while True:
            ok, message = await events.get()
            if not ok:
                if isinstance(message, (SpeechRequestError, HelperDisconnectedError)):
                    # The helper has already ended this request. Do not send
                    # cancellation or arm a timeout while the next segment starts.
                    completed = True
                raise message
            event = message["event"]
            if event == "audio":
                yield SimpleNamespace(wav_samples=message["pcm"])
            elif event in ("audio_end", "cancelled"):
                completed = True
                break
    finally:
        # Match test75 semantics: cancelling NVDA's asyncio speech task
        # cancels the model operation as part of closing that speech stream.
        # This is fire-and-forget so NVDA's main thread is never delayed.
        if not completed and _command is not None:
            try:
                _send({
                    "command": "cancel",
                    "request_id": _next_id(),
                    "speech_id": request_id,
                })
                _arm_hard_cancel(request_id)
            except (EOFError, OSError, RuntimeError):
                pass
        _streams.pop(request_id, None)
        _stream_budgets.pop(request_id, None)
        if _current_speech_id == request_id:
            _current_speech_id = None

async def speak_espeak(
    text,
    language,
    espeak_dll,
    espeak_data_parent,
    volume=None,
    appended_silence_ms=None,
):
    """Stream a temporary eSpeak request without disturbing the warm model."""
    global _current_speech_id
    _ensure_started()
    request_id = _next_id()
    loop = asyncio.get_running_loop()
    events = asyncio.Queue()
    _streams[request_id] = (loop, events)
    _current_speech_id = request_id
    with _lock:
        _inflight_speech.add(request_id)
    try:
        _send({
            "command": "speak",
            "request_id": request_id,
            "text": text,
            "language": language,
            "espeak_dll": os.fspath(espeak_dll),
            "espeak_data_parent": os.fspath(espeak_data_parent),
            "volume": volume,
            "silence_ms": appended_silence_ms,
            "fallback_engine": "espeak",
            "model_engine": "espeak",
        })
    except Exception:
        with _lock:
            _inflight_speech.discard(request_id)
        raise
    completed = False
    try:
        while True:
            ok, message = await events.get()
            if not ok:
                if isinstance(message, (SpeechRequestError, HelperDisconnectedError)):
                    completed = True
                raise message
            event = message["event"]
            if event == "audio":
                yield SimpleNamespace(wav_samples=message["pcm"])
            elif event in ("audio_end", "cancelled"):
                completed = True
                break
    finally:
        if not completed and _command is not None:
            try:
                _send({
                    "command": "cancel",
                    "request_id": _next_id(),
                    "speech_id": request_id,
                })
                _arm_hard_cancel(request_id)
            except (EOFError, OSError, RuntimeError):
                pass
        _streams.pop(request_id, None)
        if _current_speech_id == request_id:
            _current_speech_id = None

def cancel():
    if _command is None or _current_speech_id is None:
        return
    speech_id = _current_speech_id
    try:
        _request("cancel", timeout=1)
    except Exception:
        if _process and _process.poll() is None:
            _process.kill()
        return
    if speech_id is not None:
        _arm_hard_cancel(speech_id)

def terminate():
    global _shutdown, _process, _command, _events
    global _helper_generation, _model_generation, _active_config_path
    global _active_load, _active_voice_info, _current_speech_id
    _shutdown = True
    process = _process
    if process is not None and process.poll() is None and _command is not None:
        try:
            _request("shutdown", timeout=2)
        except Exception:
            pass
    if process is not None and process.poll() is None:
        process.kill()
    if process is not None:
        try:
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
    with _lock:
        _inflight_speech.clear()
    _helper_generation += 1
    _model_generation = -1
    _process = None
    _command = None
    _events = None
    _active_config_path = None
    _active_load = None
    _active_voice_info = None
    _current_speech_id = None
    _pending.clear()
    _streams.clear()
    _stream_budgets.clear()


# Synth driver instances are routinely destroyed during profile and synthesizer
# switches, so their terminate method deliberately keeps this helper warm.
# NVDA process exit is different: the helper must be fully reaped before NVDA
# can replace or remove the installed add-on directory during an update.
atexit.register(terminate)
