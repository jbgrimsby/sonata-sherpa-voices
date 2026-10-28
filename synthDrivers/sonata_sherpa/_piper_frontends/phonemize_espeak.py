"""Small NVDA eSpeak C-API adapter for Piper's Lithuanian frontend.

No subprocess, downloadable code or substitute pronunciation algorithm.
The same in-process eSpeak phonemes are passed to Piper's accent dictionary.
"""
import ctypes
import os
from pathlib import Path
import threading
import re
import unicodedata
import shutil
import tempfile
import atexit

ESPEAK_DATA_DIR = ""
ESPEAK_LOCK = threading.RLock()
_RUNTIME = None


class _PrivateRuntime:
    """A separate DLL identity: other helper engines may terminate NVDA eSpeak.

    Windows loads distinct full-path DLL copies independently. Keep the matching
    original data directory; copy code only, not dictionaries. Reference counting
    releases the private library before removing its temporary directory.
    """
    def __init__(self, source):
        self.source = source.resolve()
        self.users = 0
        self.directory = tempfile.TemporaryDirectory(prefix="Sonata-Piper-G2P-")
        self.search = os.add_dll_directory(str(source.parent))
        target = Path(self.directory.name)/"sonata-piper-espeak.dll"
        try:
            shutil.copyfile(source, target)
            self.library = ctypes.CDLL(str(target))
        except BaseException:
            self.search.close()
            self.directory.cleanup()
            raise

    def close(self):
        library = self.library
        if library is None:
            return
        self.library = None
        try:
            library.espeak_Terminate()
        finally:
            from _ctypes import FreeLibrary
            FreeLibrary(library._handle)
            library._handle = 0
            self.search.close()
            self.directory.cleanup()


def _shutdown():
    global _RUNTIME
    with ESPEAK_LOCK:
        if _RUNTIME is not None:
            _RUNTIME.close()
            _RUNTIME = None


atexit.register(_shutdown)


class EspeakPhonemizer:
    def __init__(self, espeak_data_dir):
        global _RUNTIME
        data = Path(espeak_data_dir)
        library = data.parent / "espeak.dll"
        if not library.is_file() or not data.is_dir():
            raise RuntimeError("The Piper frontend requires NVDA's paired eSpeak DLL and data")
        with ESPEAK_LOCK:
            if _RUNTIME is None:
                _RUNTIME = _PrivateRuntime(library)
            elif _RUNTIME.source != library.resolve():
                raise RuntimeError("A different eSpeak library is already used by Piper")
            self._runtime = _RUNTIME
            self._runtime.users += 1
            self._dll = self._runtime.library
        self._dll.espeak_Initialize.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int)
        self._dll.espeak_Initialize.restype = ctypes.c_int
        self._dll.espeak_SetVoiceByName.argtypes = (ctypes.c_char_p,)
        self._dll.espeak_SetVoiceByName.restype = ctypes.c_int
        self._dll.espeak_TextToPhonemesWithTerminator.argtypes = (ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int))
        self._dll.espeak_TextToPhonemesWithTerminator.restype = ctypes.c_char_p
        with ESPEAK_LOCK:
            if self._runtime.users == 1 and self._dll.espeak_Initialize(2, 300, os.fsencode(data.parent), 0x8000) <= 0:
                self.close()
                raise RuntimeError("Could not initialize Piper's eSpeak frontend")

    def close(self):
        global _RUNTIME
        with ESPEAK_LOCK:
            runtime = getattr(self, "_runtime", None)
            if runtime is None:
                return
            self._runtime = None
            self._dll = None
            runtime.users -= 1
            if not runtime.users:
                runtime.close()
                if _RUNTIME is runtime:
                    _RUNTIME = None

    def phonemize(self, voice, text, vowel_clusters=None):
        with ESPEAK_LOCK:
            if self._dll.espeak_SetVoiceByName(str(voice).encode("utf-8")) != 0:
                raise RuntimeError("eSpeak does not provide the requested voice: " + str(voice))
            storage = ctypes.create_string_buffer(str(text).encode("utf-8") + b"\0")
            pointer = ctypes.c_void_p(ctypes.addressof(storage))
            result = []
            sentence = []
            terminators = {0x80028: ".", 0x82028: "?", 0x8302d: "!", 0x41014: ",", 0x4001e: ":", 0x4101e: ";"}
            while pointer.value:
                terminator = ctypes.c_int()
                value = self._dll.espeak_TextToPhonemesWithTerminator(ctypes.byref(pointer), 1, 2, ctypes.byref(terminator))
                if value:
                    punctuation = terminators.get(terminator.value & 0xfffff, "")
                    phonemes = re.sub(r"\([^)]+\)", "", value.decode("utf-8")) + punctuation
                    if punctuation in (",", ":", ";"):
                        phonemes += " "
                    sentence.extend(unicodedata.normalize("NFD", phonemes))
                if terminator.value & 0x80000:
                    result.append(_merge_clusters(sentence, vowel_clusters))
                    sentence = []
            if sentence:
                result.append(_merge_clusters(sentence, vowel_clusters))
            return result


def _merge_clusters(phones, clusters):
    """Piper's longest-match vowel-cluster contract, before ID lookup."""
    clusters = {tuple(c) for c in clusters or ()}
    if not clusters:
        return phones
    maximum = max(map(len, clusters))
    result = []
    index = 0
    while index < len(phones):
        size = next((n for n in range(min(maximum, len(phones)-index), 1, -1)
                     if tuple(phones[index:index+n]) in clusters), 1)
        result.append("".join(phones[index:index+size]))
        index += size
    return result
