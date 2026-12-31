"""Separate pinned0.9engine for exactly30public banks on each admitted model."""
import ctypes
import json
import os
from pathlib import Path
import threading

from phonon_compact_engine import PhononCompactEngine
from phonon_engine import FrameFn,Result
from phonon_public_profile import profile,validate_config,verify


class PhononPublicEngine(PhononCompactEngine):
    def __init__(self,config_path):
        self._handle=None;self._dll_dir=None;self._worker=None;self._stop=threading.Event()
        config=json.loads(Path(config_path).read_text('utf8'));key=validate_config(config)
        root=Path(config_path).resolve().parent;verify(root,key)
        self._voice_ids=profile(key)['native_voice_ids'];self._speaker=None
        self._default_speaker=profile(key)['default_speaker']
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
            self._handle=self._dll.ptts_new(str(root).encode('utf8'),0,b'none')
            if not self._handle:raise RuntimeError(self._error())
            if not self._dll.ptts_set_language(self._handle,b'none'):raise RuntimeError(self._error())
            if not self._dll.ptts_set_temperature(self._handle,.3):raise RuntimeError(self._error())
            self._dll.ptts_set_seed(self._handle,4242424242424242)
            self._select(self._default_speaker)
        except BaseException:
            self.close();raise

    def configure_banks(self,root):
        raise ValueError('Only the installed30public voices are supported;no cloning/custom banks')

    def stream(self,text,cancel_check=None,speaker=None):
        yield from super().stream(text,cancel_check,self._default_speaker if speaker is None else speaker)
