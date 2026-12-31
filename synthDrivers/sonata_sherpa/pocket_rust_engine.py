"""Sonata helper adapter for the local, authenticated small-Pocket worker."""
from collections import OrderedDict
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import http.client
import importlib.util
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import tempfile
import time
from urllib.parse import urlencode

import numpy as np

_ADDON_ROOT = Path(__file__).resolve().parents[2]

try:
    from .native_cpu import select_runtime
except ImportError:
    from native_cpu import select_runtime

try:
    from . import pocket_variants as variants
except ImportError:
    spec = importlib.util.spec_from_file_location("sonata_pocket_variants", Path(__file__).with_name("pocket_variants.py"))
    variants = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(variants)


def _change_stamp(path):
    """NTFS/ReFS file identity + change time, not a size/mtime-only shortcut."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    volume = ctypes.create_unicode_buffer(1024)
    filesystem = ctypes.create_unicode_buffer(32)
    if not kernel.GetVolumePathNameW(str(path), volume, len(volume)) or not kernel.GetVolumeInformationW(volume.value, None, 0, None, None, None, filesystem, len(filesystem)):
        return None
    if filesystem.value.upper() not in {"NTFS", "REFS"}:
        return None
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(path), 0x80, 7, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return None
    try:
        basic, identity = ctypes.create_string_buffer(40), ctypes.create_string_buffer(24)
        if not kernel.GetFileInformationByHandleEx(handle, 0, basic, 40) or not kernel.GetFileInformationByHandleEx(handle, 18, identity, 24):
            return None
        # Exclude access time: our own reads must not invalidate an otherwise valid bank.
        return basic.raw[:8]+basic.raw[16:32]+identity.raw
    finally:
        kernel.CloseHandle(handle)


class _WorkerJob:
    """Windows closes the worker when its owning helper exits, including a crash."""
    def __init__(self, process):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel, self.handle = kernel, kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION: six 64-bit counters/pointers after
        # BASIC_LIMIT_INFORMATION (64 bytes on x64) and IO_COUNTERS (48 bytes).
        info = ctypes.create_string_buffer(144)
        ctypes.c_uint32.from_buffer(info, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(self.handle, 9, info, 144) or not kernel.AssignProcessToJobObject(self.handle, wintypes.HANDLE(process._handle)):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


@dataclass(frozen=True)
class PreparedSmallVoice:
    source: Path
    conditioning: Path
    stamp: object


class PocketTTSRust:
    sample_rate = 24000

    @property
    def lsd_steps(self):
        return 1  # Both distilled heads are one-step by design.

    @lsd_steps.setter
    def lsd_steps(self, value):
        if int(value) < 1:
            raise ValueError("Pocket sampler steps must be positive")
        self.requested_lsd_steps = int(value)

    def __init__(self, models_dir, language, temperature=.3, eos_threshold=-1, **unused):
        self.bundle_dir = Path(models_dir).absolute()
        self.definition = next((v for v in variants.SMALL_VARIANTS.values() if v["bundle"] == language), None)
        if self.definition is None:
            raise ValueError("Unsupported Pocket small variant")
        self.temperature, self.eos_threshold = float(temperature), float(eos_threshold)
        self.lsd_steps = 4
        self._converter = variants.BankConverter(self.bundle_dir.parent.parent / "onnx/mimi_encoder.onnx",
                                               self.bundle_dir / "model.safetensors", self.definition["width"], self.definition["sha256"])
        self._voices = OrderedDict()
        self._process = self._job = self._connection = None
        self._log = None
        self._lock = threading.RLock()
        self._auth = secrets.token_hex(32)
        self.last_stream_metrics = None
        directory = Path(__file__).parent / "pocket_rust"
        self._exe = select_runtime(directory / "pocket-tts.exe", directory / "pocket-tts-generic.exe")
        config = json.loads((self.bundle_dir / "config.json").read_text(encoding="utf-8"))
        config["weights_path"] = str(self.bundle_dir / "model.safetensors")
        config["flow_lm"]["lookup_table"]["tokenizer_path"] = str(self.bundle_dir / "tokenizer.model")
        config["default_temperature"] = self.temperature
        config["default_eos_threshold"] = self.eos_threshold
        fastdec_path = _ADDON_ROOT/'libs/sonata_pocket_fastdec.py'
        spec = importlib.util.spec_from_file_location('_sonata_rust_fastdec', fastdec_path)
        fastdec = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fastdec)
        config['fast_decoder'] = str(fastdec.asset(_ADDON_ROOT, 'rust'))
        self._quantize = self.definition['bundle'] == variants.SMALL_VARIANTS['small']['bundle']
        self.native_health = None
        self._config_path = self.bundle_dir / ".sonata-runtime-config.yaml"
        temporary = self._config_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(config), encoding="utf-8")
        os.replace(temporary, self._config_path)

    def prepare_voice_state(self, voice):
        bank = voice.source if isinstance(voice, PreparedSmallVoice) else Path(voice).absolute()
        if not bank.is_file():
            raise ValueError("Pocket speaker bank is unavailable")
        stamp = _change_stamp(bank)
        metadata=bank.with_suffix('.pocket-voice.json')
        if metadata.is_file():
            metadata_stamp=_change_stamp(metadata)
            stamp=(stamp,metadata_stamp) if stamp is not None and metadata_stamp is not None else None
        cached = self._voices.pop(bank, None)
        if cached is not None and stamp is not None and cached.stamp == stamp and cached.conditioning.is_file():
            prepared = cached
        else:
            prepared = PreparedSmallVoice(bank, self._converter.convert(bank), stamp)
        self._voices[bank] = prepared
        while len(self._voices) > 4:
            self._voices.popitem(last=False)
        return prepared

    def _new_connection(self, timeout=60):
        return http.client.HTTPConnection("127.0.0.1", self._port, timeout=timeout)

    def _start(self, prepared):
        if self._process is not None:
            if self._process.poll() is not None:
                # A child exit must not leave a healthy helper's retained model
                # permanently unusable. Drop its handles and restart below.
                self.close()
            else:
                return
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self._port = listener.getsockname()[1]
        env = os.environ.copy()
        for name in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "POCKET_TEST_TEXT_TRACE", "POCKET_STARTUP_TRACE"):
            env.pop(name, None)
        env.update(RAYON_NUM_THREADS="2", HF_HUB_OFFLINE="1", FIRST_CHUNK_LENGTH_SECONDS="0",
                   POCKET_FIRST_FRAME_BARRIER="1", SONATA_POCKET_AUTH=self._auth)
        # Native cache defaults to a hidden folder beside each derived bank.
        # Do not place every speaker's cache under whichever speaker loaded first.
        env.pop("POCKET_VOICE_CACHE_DIR", None)
        for name in ('SONATA_FASTDEC_WEIGHTS','SONATA_FASTDEC_TRACE','SONATA_FASTDEC_LOAD_REPORT','SONATA_FASTDEC_PARITY'):
            env.pop(name, None)
        args = [str(self._exe), "serve", "--quiet", "--config", str(self._config_path), "--host", "127.0.0.1",
                "--port", str(self._port), "--default-voice", str(prepared.conditioning), "--allow-local-voices"]
        args.append('--quantize' if self._quantize else '--no-quantize')
        try:
            self._log = tempfile.TemporaryFile(mode="w+b")
            self._process = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL,
                                             stdout=self._log, stderr=self._log,
                                             creationflags=subprocess.CREATE_NO_WINDOW)
            self._job = _WorkerJob(self._process)
            deadline = time.monotonic()+40
            while time.monotonic() < deadline:
                if self._process.poll() is not None:
                    self._log.seek(0)
                    detail = self._log.read().decode("utf-8", errors="replace")[-2500:]
                    raise RuntimeError("Pocket small worker could not initialize: "+detail)
                connection = self._new_connection(.2)
                try:
                    connection.request("GET", "/health")
                    response = connection.getresponse()
                    if response.status == 200:
                        health = json.loads(response.read())
                        if health.get('status') == 'healthy':
                            if (health.get('decoder') != 'fastdec' or health.get('original_decoder_loaded') is not False
                                    or health.get('quantized') is not self._quantize):
                                raise RuntimeError('Pocket worker decoder/precision does not match the selected variant')
                            self.native_health = health
                            return
                except (OSError, ValueError, http.client.HTTPException):
                    pass
                finally:
                    connection.close()
                time.sleep(.025)
            raise TimeoutError("Pocket small worker startup timed out")
        except BaseException:
            self.close()
            raise

    def _headers(self):
        return {"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Bearer "+self._auth}

    def prepare_voice_cache(self, voice):
        prepared = self.prepare_voice_state(voice)
        self._start(prepared)
        connection = self._new_connection()
        try:
            connection.request("POST", "/prepare", urlencode({"voice_path": str(prepared.conditioning)}), self._headers())
            response = connection.getresponse()
            if response.status != 200 or not json.loads(response.read()).get("prepared"):
                raise RuntimeError("Pocket small speaker preparation failed")
        finally:
            connection.close()
        return prepared

    def stream(self, text, voice, cancel_check=None, **unused):
        prepared = self.prepare_voice_state(voice)
        self._start(prepared)
        began, samples = time.perf_counter(), 0
        # Clause boundaries are handled by ModelHost. The exact tokenizer inside
        # Rust enforces the additional 20-token cap without guessing token counts.
        connection = self._new_connection()
        with self._lock:
            self._connection = connection
        try:
            if cancel_check and cancel_check():
                return
            values = {"text": text, "voice_path": str(prepared.conditioning), "temperature": self.temperature,
                      "eos_threshold": self.eos_threshold, "max_tokens": 20}
            connection.request("POST", "/tts", urlencode(values), self._headers())
            response = connection.getresponse()
            if response.status != 200:
                raise RuntimeError("Pocket small rejected this speech request: "+str(response.status))
            header = response.read(44)
            if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
                raise RuntimeError("Pocket small returned invalid audio")
            while not (cancel_check and cancel_check()):
                pcm = response.read(3840)
                if not pcm:
                    break
                if len(pcm) % 2:
                    raise RuntimeError("Pocket small returned incomplete PCM")
                samples += len(pcm)//2
                yield np.frombuffer(pcm, dtype="<i2").astype(np.float32)/32768.0
        except (OSError, http.client.HTTPException):
            if not (cancel_check and cancel_check()):
                raise
        finally:
            with self._lock:
                if self._connection is connection:
                    self._connection = None
            connection.close()
            elapsed = max(time.perf_counter()-began, 1e-6)
            self.last_stream_metrics = {"temperature": self.temperature, "eos_threshold": self.eos_threshold,
                                        "lsd_steps": 1, "requested_lsd_steps": self.requested_lsd_steps,
                                        "sampler_constraint": "native distilled drifting/pointwise head is one-step",
                                        "production_factor": samples/24000/elapsed,
                                        "generation_seconds": elapsed, "decoded_audio_sec": samples/24000}

    def cancel(self):
        with self._lock:
            connection = self._connection
        if connection:
            if connection.sock:
                try:
                    connection.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            connection.close()

    def close(self):
        self.cancel()
        if self._job:
            self._job.close()
            self._job = None
        if self._process:
            if self._process.poll() is None:
                self._process.terminate()
            self._process.wait(timeout=8)
            self._process = None
        if self._log:
            self._log.close()
            self._log = None


