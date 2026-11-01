"""Helper-owned eSpeak leases, isolated by DLL, dictionary and task type.

Only this module initializes/terminates custom-adapter eSpeak instances. A warm
model owns a lease; an operation borrows an additional lease until its native
calls finish. Voice selection and phonemization are one locked transaction.
Audio callbacks/parameters use a separate DLL identity from phonemizers.
"""
from contextlib import contextmanager
import atexit
import ctypes
import os
from pathlib import Path
import shutil
import tempfile
import threading

_LOCK = threading.RLock()
_RUNTIMES = {}


def _bind(library):
    for name, args, result in (
        ("espeak_Initialize", (ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int), ctypes.c_int),
        ("espeak_Terminate", (), ctypes.c_int),
        ("espeak_SetVoiceByName", (ctypes.c_char_p,), ctypes.c_int),
        ("espeak_TextToPhonemes", (ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int), ctypes.c_char_p),
        ("espeak_TextToPhonemesWithTerminator", (ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int)), ctypes.c_char_p),
    ):
        function = getattr(library, name)
        function.argtypes, function.restype = args, result


class _Runtime:
    def __init__(self, source, parent):
        self.users = 0
        self.operations = 0
        self.lock = threading.RLock()
        self.library = None
        self.initialized = False
        # The registry releases the DLL before deleting its directory, including
        # interpreter shutdown. tempfile's earlier finalizer cannot unload it.
        self.directory = tempfile.TemporaryDirectory(prefix="Sonata-eSpeak-", delete=False)
        self.search = None
        try:
            self.search = os.add_dll_directory(str(source.parent))
            # Each data/task combination has its own full-path DLL identity.
            # Never load the original DLL used by an independently managed host.
            target = Path(self.directory.name) / "sonata-espeak.dll"
            shutil.copyfile(source, target)
            self.library = ctypes.CDLL(str(target))
            _bind(self.library)
            self.sample_rate = self.library.espeak_Initialize(2, 300, os.fsencode(parent), 0x8000)
            if self.sample_rate <= 0:
                raise RuntimeError("Could not initialize the shared eSpeak runtime")
            self.initialized = True
        except BaseException:
            self.close()
            raise

    def close(self):
        library, self.library = self.library, None
        try:
            if library is not None:
                try:
                    if self.initialized:
                        library.espeak_Terminate()
                finally:
                    from _ctypes import FreeLibrary
                    FreeLibrary(library._handle)
                    library._handle = 0
        finally:
            self.initialized = False
            if self.search is not None:
                self.search.close()
                self.search = None
            self.directory.cleanup()


def _release(key, runtime):
    with _LOCK:
        if _RUNTIMES.get(key) is not runtime:
            return  # An idle registry entry was already closed at process exit.
        runtime.users -= 1
        if runtime.users == 0:
            del _RUNTIMES[key]
            runtime.close()


def _shutdown():
    with _LOCK:
        for key, runtime in list(_RUNTIMES.items()):
            # Never tear down a native call still executing on another thread.
            # Normal helper exit has joined its workers before this hook runs.
            if not runtime.operations:
                del _RUNTIMES[key]
                runtime.close()


atexit.register(_shutdown)


class EspeakClient:
    def __init__(self, dll_path, data_parent, voice=None, *, fallback=False, purpose="phonemes"):
        self._runtime = None
        source, parent = Path(dll_path).resolve(), Path(data_parent).resolve()
        if not source.is_file() or not (parent / "espeak-ng-data").is_dir():
            raise RuntimeError("The paired eSpeak DLL and language data are unavailable")
        if purpose not in ("phonemes", "audio"):
            raise ValueError("Unknown eSpeak task type")
        self._key = (os.path.normcase(str(source)), os.path.normcase(str(parent)), purpose)
        self.voice, self.fallback = voice, fallback
        # Publish only a completely initialized instance. Concurrent warm-model
        # loading cannot mistake an acquired-but-not-yet-initialized first user.
        with _LOCK:
            runtime = _RUNTIMES.get(self._key)
            if runtime is None:
                runtime = _Runtime(source, parent)
                _RUNTIMES[self._key] = runtime
            runtime.users += 1
            self._runtime = runtime
        try:
            if voice is not None:
                with self.operation():
                    pass
        except BaseException:
            self.close()
            raise

    @property
    def sample_rate(self):
        with _LOCK:
            if self._runtime is None:
                raise RuntimeError("The eSpeak client is closed")
            return self._runtime.sample_rate

    @contextmanager
    def operation(self, voice=None):
        with _LOCK:
            runtime = self._runtime
            if runtime is None:
                raise RuntimeError("The eSpeak client is closed")
            runtime.users += 1
            runtime.operations += 1
        try:
            with runtime.lock:
                language = self.voice if voice is None else voice
                if language is not None:
                    language = str(language).replace("_", "-").casefold()
                    result = runtime.library.espeak_SetVoiceByName(language.encode("utf-8"))
                    if result and self.fallback and "-" in language:
                        result = runtime.library.espeak_SetVoiceByName(language.split("-", 1)[0].encode("utf-8"))
                    if result:
                        raise RuntimeError("eSpeak has no voice for " + language)
                yield runtime.library
        finally:
            with _LOCK:
                runtime.operations -= 1
                _release(self._key, runtime)

    def phonemes(self, text, mode=2, *, errors="strict"):
        with self.operation() as library:
            storage = ctypes.create_string_buffer(str(text).encode("utf-8", errors=errors) + b"\0")
            pointer = ctypes.c_void_p(ctypes.addressof(storage))
            parts = []
            while pointer.value:
                value = library.espeak_TextToPhonemes(ctypes.byref(pointer), 1, mode)
                if not value:
                    break
                parts.append(value.decode("utf-8"))
            return parts

    def close(self):
        with _LOCK:
            runtime, self._runtime = self._runtime, None
            if runtime is not None:
                _release(self._key, runtime)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __del__(self):
        # Constructors can fail before acquiring a lease; close is idempotent.
        self.close()
