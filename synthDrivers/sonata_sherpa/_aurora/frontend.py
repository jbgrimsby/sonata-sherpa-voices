"""Compact g2p_en-compatible native frontend for isolated Aurora assessment.

No torch, transformers, g2p_en or NLTK import. Uses only the independently
attributed STEER pronunciation data, not its acoustic or speaker weights.
This is a Sonata adapter, not an official Aurora frontend.
"""
import ctypes
from pathlib import Path
import threading

import hashlib


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


ASSETS = {
    "gru.bin": "0cd8b8c3baf1a5000680190e8db4d1a2d3e092377182c41876b106a85a52aa49",
    "lexicon.bin": "7a493737376cfc027622cc611380762ed544a11d83eaf222924b54ffbc742d6a",
    "oov.bin": "3165504f8c154690b2ade69e7ff26489a95cfa7449809d826c6411b83051b317",
    "unicode.bin": "11ebc8a63194e71576e7cf199d81b2d12474bbdf8c62a07b31c79cd4f6a0e48b",
    "SYMBOLS.txt": "3f49524bdab6adf98e51c1021d754f6e4198c853b18a982bf854a3e0bd918c31",
    "hetero.tsv": "16ee9cd00f5c9de4fbe7d561c71f338d397f40b5973fe6116ffa16b23bcbcdc9",
}


class NativeFrontend:
    def __init__(self, dll, assets):
        self.front = None
        self.lock = threading.RLock()
        self.path = Path(dll).resolve()
        assets = Path(assets).resolve()
        for name, expected in ASSETS.items():
            if sha(assets / name) != expected:
                raise ValueError("Pronunciation asset checksum mismatch: " + name)
        self.dll = ctypes.CDLL(str(self.path))
        self.dll.aurora_front_create.argtypes = [ctypes.c_char_p]
        self.dll.aurora_front_create.restype = ctypes.c_void_p
        self.dll.aurora_front_destroy.argtypes = [ctypes.c_void_p]
        self.dll.aurora_front_destroy.restype = None
        self.dll.aurora_front_error.argtypes = []
        self.dll.aurora_front_error.restype = ctypes.c_char_p
        self.dll.aurora_front_symbol.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.dll.aurora_front_symbol.restype = ctypes.c_char_p
        self.dll.aurora_front_tokenize.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_int]
        self.dll.aurora_front_tokenize.restype = ctypes.c_int
        self.front = self.dll.aurora_front_create(str(assets).encode('utf-8'))
        if not self.front:
            raise RuntimeError(self.dll.aurora_front_error().decode('utf-8', errors='replace'))
        self.symbols = {-1: " "}
        for index in range(118):
            value = self.dll.aurora_front_symbol(self.front, index)
            if value is None:
                self.close()
                raise ValueError("Missing native symbol")
            self.symbols[index] = value.decode('utf-8')

    def __call__(self, text):
        if '\0' in text or len(text.encode('utf-8')) > 8192:
            raise ValueError("Invalid or overlong text")
        with self.lock:
            if not self.front:
                raise RuntimeError("Native frontend is closed")
            buffer = (ctypes.c_int * 65536)()
            count = self.dll.aurora_front_tokenize(self.front, text.encode('utf-8'), buffer, len(buffer))
            if count < 0:
                raise RuntimeError(self.dll.aurora_front_error().decode('utf-8', errors='replace'))
            return [self.symbols[buffer[index]] for index in range(count)]

    def close(self):
        with self.lock:
            if self.front:
                self.dll.aurora_front_destroy(self.front)
                self.front = None
