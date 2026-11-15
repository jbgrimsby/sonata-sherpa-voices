# coding: utf-8
"""Persistent ItoFS bridge using the helper-owned, shared eSpeak frontend."""
import ctypes
import os
from pathlib import Path
import re
import threading

from espeak_runtime import EspeakClient

# Original ItoFS punctuation preservation and auto-period contract.
_PUNCTUATION = ';:,.!?¡¿—…"«»“”'
_PIECES = re.compile('([' + re.escape(_PUNCTUATION) + '])')
_NATIVE_LOCK = threading.RLock()  # Ito's shared symbol table, not inference.


class ItoEngine:
    def __init__(self, config_path, espeak_data_parent=None):
        import json
        self._handle = self._dll_dir = self._espeak = None
        self._lock = threading.RLock()
        config_path = Path(config_path)
        config = json.loads(config_path.read_text(encoding="utf-8"))
        self.sample_rate = int(config.get("sample_rate", 16000))
        if not espeak_data_parent:
            raise RuntimeError("Ito needs the paired eSpeak DLL and language data")
        engine_dir = Path(__file__).resolve().parent / "ito_native"
        try:
            self._espeak = EspeakClient(Path(espeak_data_parent) / "espeak.dll",
                                        espeak_data_parent, "en-us")
            self._dll_dir = os.add_dll_directory(os.fspath(engine_dir))
            self._dll = ctypes.CDLL(os.fspath(engine_dir / "ito_tts.dll"))
            self._dll.ito_create.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
            self._dll.ito_create.restype = ctypes.c_void_p
            self._dll.ito_destroy.argtypes = [ctypes.c_void_p]
            self._dll.ito_destroy.restype = None
            self._dll.ito_sample_rate.argtypes = [ctypes.c_void_p]
            self._dll.ito_sample_rate.restype = ctypes.c_int
            self._dll.ito_begin_phonemes.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
            self._dll.ito_begin_phonemes.restype = ctypes.c_int
            self._dll.ito_next_chunk.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_int16))]
            self._dll.ito_next_chunk.restype = ctypes.c_int
            model = config_path.parent / config.get("model", "model.bin")
            with _NATIVE_LOCK:
                self._handle = self._dll.ito_create(
                    os.fsencode(model), int(config.get("chunk_frames", 4)),
                    int(config.get("activation_bits", 8)),
                )
            if not self._handle:
                raise RuntimeError("Ito could not load its model")
            self.sample_rate = int(self._dll.ito_sample_rate(self._handle))
        except BaseException:
            self.close()
            raise

    def close(self):
        with self._lock:
            if self._handle:
                self._dll.ito_destroy(self._handle)
                self._handle = None
            if self._espeak is not None:
                self._espeak.close()
                self._espeak = None
            if self._dll_dir is not None:
                self._dll_dir.close()
                self._dll_dir = None

    def _phonemes(self, text):
        if not text.rstrip(' \t\n\r').endswith(tuple(_PUNCTUATION)):
            text += '.'
        parts = []
        # Hold voice ownership across punctuation-separated spans as well.
        with self._espeak.operation():
            for piece in _PIECES.split(text):
                if len(piece) == 1 and piece in _PUNCTUATION:
                    parts.append(piece)
                elif piece:
                    for clause in self._espeak.phonemes(piece):
                        if parts and not parts[-1].endswith(' '):
                            parts.append(' ')
                        parts.append(clause)
        return ''.join(parts)

    def generate(self, text, cancel_event=None, seed=42):
        if cancel_event and cancel_event.is_set():
            return
        with self._lock:
            if not self._handle:
                raise RuntimeError("Ito is closed")
            phonemes = self._phonemes(text)
            with _NATIVE_LOCK:
                if self._dll.ito_begin_phonemes(self._handle, phonemes.encode("utf-8"), seed) < 0:
                    raise RuntimeError("Ito rejected the phonemes")
        pointer = ctypes.POINTER(ctypes.c_int16)()
        while not (cancel_event and cancel_event.is_set()):
            with self._lock:
                if not self._handle:
                    return
                count = self._dll.ito_next_chunk(self._handle, ctypes.byref(pointer))
                if count < 0:
                    raise RuntimeError("Ito synthesis failed")
                if count == 0:
                    break
                chunk = ctypes.string_at(pointer, count * 2)
            yield chunk
