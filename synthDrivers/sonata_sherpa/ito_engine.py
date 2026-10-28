# coding: utf-8
"""Persistent ctypes bridge for the ItoFS CPU speech engine."""
import ctypes
import os
from pathlib import Path


class ItoEngine:
    def __init__(self, config_path, espeak_data_parent=None):
        import json
        config_path = Path(config_path)
        config = json.loads(config_path.read_text(encoding="utf-8"))
        self.sample_rate = int(config.get("sample_rate", 16000))
        engine_dir = Path(__file__).resolve().parent / "ito_native"
        self._dll_dir = os.add_dll_directory(os.fspath(engine_dir))
        self._espeak_dll_dir = (
            os.add_dll_directory(os.fspath(espeak_data_parent))
            if espeak_data_parent else None
        )
        self._dll = ctypes.CDLL(os.fspath(engine_dir / "ito_tts.dll"))
        self._dll.ito_create.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        self._dll.ito_create.restype = ctypes.c_void_p
        self._dll.ito_destroy.argtypes = [ctypes.c_void_p]
        self._dll.ito_sample_rate.argtypes = [ctypes.c_void_p]
        self._dll.ito_sample_rate.restype = ctypes.c_int
        self._dll.ito_begin_text.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        self._dll.ito_begin_text.restype = ctypes.c_int
        self._dll.ito_next_chunk.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_int16)),
        ]
        self._dll.ito_next_chunk.restype = ctypes.c_int
        self._dll.ito_set_espeak_data_parent.argtypes = [ctypes.c_char_p]
        if espeak_data_parent:
            self._dll.ito_set_espeak_data_parent(os.fsencode(espeak_data_parent))
        model = config_path.parent / config.get("model", "model.bin")
        self._handle = self._dll.ito_create(
            os.fsencode(model), int(config.get("chunk_frames", 4)),
            int(config.get("activation_bits", 8)),
        )
        if not self._handle:
            raise RuntimeError("Ito could not load its model")
        self.sample_rate = int(self._dll.ito_sample_rate(self._handle))

    def close(self):
        if getattr(self, "_handle", None):
            self._dll.ito_destroy(self._handle)
            self._handle = None
        if getattr(self, "_dll_dir", None):
            self._dll_dir.close()
            self._dll_dir = None
        if getattr(self, "_espeak_dll_dir", None):
            self._espeak_dll_dir.close()
            self._espeak_dll_dir = None

    def generate(self, text, cancel_event=None, seed=42):
        if self._dll.ito_begin_text(self._handle, text.encode("utf-8"), seed) < 0:
            raise RuntimeError("Ito rejected the text")
        pointer = ctypes.POINTER(ctypes.c_int16)()
        while not (cancel_event and cancel_event.is_set()):
            count = self._dll.ito_next_chunk(self._handle, ctypes.byref(pointer))
            if count < 0:
                raise RuntimeError("Ito synthesis failed")
            if count == 0:
                break
            yield ctypes.string_at(pointer, count * 2)
