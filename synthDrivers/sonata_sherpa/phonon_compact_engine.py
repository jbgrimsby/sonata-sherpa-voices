"""Separate pinned 0.9 compact runtime; reuse proven bounded Phonon transport."""
import ctypes
import json
import os
from pathlib import Path
import threading

from phonon_engine import PhononEngine,FrameFn,Result
from phonon_compact_profile import profile,verify,validate_config
from piper_hebrew_engine import text_chunks

class PhononCompactEngine(PhononEngine):
    def __init__(self,config_path):
        self._handle=None;self._dll_dir=None;self._worker=None;self._stop=threading.Event()
        root=Path(config_path).resolve().parent
        config=json.loads(Path(config_path).read_text('utf-8'));validate_config(config);verify(root)
        if any((root/n).exists() for n in ('voices','embeddings','default-voice.safetensors')):
            raise ValueError('Compact Phonon permits only the pinned nine built-in voices')
        self._voice_ids=profile()['native_voice_ids'];self._speaker=None
        os.environ.setdefault('RAYON_NUM_THREADS','1')
        directory=Path(__file__).with_name('_phonon_compact')
        self._dll_dir=os.add_dll_directory(str(directory))
        try:
            self._dll=ctypes.CDLL(str(directory/'ptts_ffi.dll'))
            for name,args,restype in [
                ('ptts_new',[ctypes.c_char_p,ctypes.c_uint32,ctypes.c_char_p],ctypes.c_void_p),
                ('ptts_free',[ctypes.c_void_p],None),('ptts_last_error',[ctypes.c_void_p],ctypes.c_char_p),
                ('ptts_set_voice',[ctypes.c_void_p,ctypes.c_char_p],ctypes.c_bool),
                ('ptts_set_language',[ctypes.c_void_p,ctypes.c_char_p],ctypes.c_bool),
                ('ptts_set_temperature',[ctypes.c_void_p,ctypes.c_float],ctypes.c_bool),
                ('ptts_set_seed',[ctypes.c_void_p,ctypes.c_uint64],None),
                ('ptts_speak',[ctypes.c_void_p,ctypes.c_char_p,FrameFn,ctypes.c_void_p,ctypes.POINTER(Result)],ctypes.c_bool)]:
                fn=getattr(self._dll,name);fn.argtypes=args;fn.restype=restype
            self._handle=self._dll.ptts_new(str(root).encode('utf-8'),0,b'none')
            if not self._handle:raise RuntimeError(self._error())
            if not self._dll.ptts_set_language(self._handle,b'none'):raise RuntimeError(self._error())
            if not self._dll.ptts_set_temperature(self._handle,.3):raise RuntimeError(self._error())
            self._dll.ptts_set_seed(self._handle,4242424242424242)
            self._select(0)
        except BaseException:
            self.close();raise

    def _select(self,speaker):
        if type(speaker) is not int or str(speaker) not in self._voice_ids:raise ValueError('Unknown compact Phonon speaker')
        if self._worker is not None and self._worker.is_alive():raise RuntimeError('Compact Phonon is still stopping')
        if self._speaker!=speaker:
            if not self._dll.ptts_set_voice(self._handle,self._voice_ids[str(speaker)].encode('ascii')):raise RuntimeError(self._error())
            self._speaker=speaker

    def stream(self,text,cancel_check=None,speaker=None):
        if '\0' in text:raise ValueError('NUL in compact Phonon text')
        self._select(0 if speaker is None else speaker)
        cancelled=cancel_check or (lambda:False)
        for chunk in text_chunks(text,cancel_check=cancelled):
            if cancelled():return
            yield from self._stream_chunk(chunk,cancelled)
