"""Pinned Phonon C ABI, bounded streaming queue; no Torch or model downloads."""
import ctypes
import json
import os
from pathlib import Path
import queue
import threading
import shutil
import tempfile

import numpy as np

from native_cpu import select_runtime

from phonon_profile import profile,verify
from piper_hebrew_engine import text_chunks
from phonon_banks import BankError,discover,read_bank,labels


class Result(ctypes.Structure):
    _fields_=[('frames',ctypes.c_uint32),('samples',ctypes.c_size_t),
              ('ttfa_ms',ctypes.c_double),('total_ms',ctypes.c_double)]


FrameFn=ctypes.CFUNCTYPE(ctypes.c_bool,ctypes.POINTER(ctypes.c_float),ctypes.c_size_t,ctypes.c_void_p)


class PhononEngine:
    sample_rate=24000

    def __init__(self,config_path):
        self._handle=None;self._dll_dir=None;self._worker=None;self._stop=threading.Event()
        root=Path(config_path).resolve().parent
        self._checkpoint_root=root;self._bank_root=None;self._banks={}
        self._active_speaker=0;self._view=None
        config=json.loads(Path(config_path).read_text('utf-8'))
        expected=profile()
        for key in ('engine','pipeline','model','sample_rate','native_voice_ids','speakers','default_speaker','model_revision'):
            if config.get(key)!=expected[key]:raise ValueError('Phonon profile mismatch: '+key)
        verify(root)
        if any((root/name).exists() for name in ('voices','embeddings')):
            raise ValueError('This Phonon profile permits only its pinned default voice')
        # The native library owns its Rayon pool. Keep it bounded independently
        # of the two simultaneous models the helper may retain.
        os.environ.setdefault('RAYON_NUM_THREADS','1')
        directory=Path(__file__).with_name('_phonon')
        self._dll_dir=os.add_dll_directory(str(directory))
        try:
            self._dll=ctypes.CDLL(str(select_runtime(directory/'ptts_ffi.dll', directory/'ptts_ffi_generic.dll')))
            self._dll.ptts_new.argtypes=[ctypes.c_char_p,ctypes.c_uint32,ctypes.c_char_p]
            self._dll.ptts_new.restype=ctypes.c_void_p
            self._dll.ptts_free.argtypes=[ctypes.c_void_p];self._dll.ptts_free.restype=None
            self._dll.ptts_last_error.argtypes=[ctypes.c_void_p];self._dll.ptts_last_error.restype=ctypes.c_char_p
            self._dll.ptts_set_voice.argtypes=[ctypes.c_void_p,ctypes.c_char_p];self._dll.ptts_set_voice.restype=ctypes.c_bool
            self._dll.ptts_set_language.argtypes=[ctypes.c_void_p,ctypes.c_char_p];self._dll.ptts_set_language.restype=ctypes.c_bool
            self._dll.ptts_speak.argtypes=[ctypes.c_void_p,ctypes.c_char_p,FrameFn,ctypes.c_void_p,ctypes.POINTER(Result)]
            self._dll.ptts_speak.restype=ctypes.c_bool
            self._handle=self._dll.ptts_new(str(root).encode('utf-8'),0,b'none')
            if not self._handle:raise RuntimeError(self._error())
            if not self._dll.ptts_set_voice(self._handle,b'default'):raise RuntimeError(self._error())
            # Root driver text preparation remains the one number/letter path.
            if not self._dll.ptts_set_language(self._handle,b'none'):raise RuntimeError(self._error())
        except BaseException:
            self.close();raise

    def _error(self):
        message=self._dll.ptts_last_error(self._handle)
        return message.decode('utf-8',errors='replace') if message else 'Phonon native operation failed'

    def configure_banks(self,root):
        rows=discover(root)
        self._bank_root=Path(root).absolute();self._banks=rows
        return labels(rows)

    def validate_speaker(self,speaker):
        speaker=int(speaker)
        if speaker!=0 and speaker not in getattr(self,'_banks',{}):
            raise BankError('Selected Phonon speaker is unavailable;no substitute was used')
        return speaker

    def _select_speaker(self,speaker):
        speaker=self.validate_speaker(speaker)
        data=None
        if speaker:
            try:data=read_bank(self._bank_root,self._banks[speaker]['digest'])
            except (OSError,ValueError) as error:
                raise BankError('Selected Phonon bank failed verification;no substitute was used') from error
        if speaker==getattr(self,'_active_speaker',0):return
        if self._worker is not None and self._worker.is_alive():raise BankError('Phonon is still stopping')
        view=None;root=self._checkpoint_root;voice=b'default'
        try:
            if speaker:
                from phonon_profile import ASSETS
                if shutil.disk_usage(tempfile.gettempdir()).free<sum(n for n,_ in ASSETS.values())+8*1024**2:
                    raise BankError('Insufficient temporary space for selected Phonon bank')
                view=tempfile.TemporaryDirectory(prefix='sonata-phonon-bank-')
                root=Path(view.name)
                for name in ASSETS:shutil.copyfile(self._checkpoint_root/name,root/name)
                verify(root)
                (root/'voices').mkdir()
                native='bank-'+self._banks[speaker]['digest'];voice=native.encode('ascii')
                (root/'voices'/(native+'.safetensors')).write_bytes(data)
            # One native model instance only. Never fall back to default when
            # construction or explicit selection fails after releasing this one.
            if self._handle:self._dll.ptts_free(self._handle);self._handle=None
            if self._view:self._view.cleanup();self._view=None
            self._active_speaker=None
            self._handle=self._dll.ptts_new(str(root).encode('utf8'),0,b'none')
            if not self._handle:raise BankError('Selected Phonon model could not load')
            if not self._dll.ptts_set_voice(self._handle,voice):
                raise BankError('Requested Phonon bank could not be selected')
            if not self._dll.ptts_set_language(self._handle,b'none'):
                raise BankError('Phonon language policy could not be preserved')
            self._view=view;view=None;self._active_speaker=speaker
        except BaseException:
            if self._active_speaker is None and self._handle:
                self._dll.ptts_free(self._handle);self._handle=None
            raise
        finally:
            if view:view.cleanup()

    def _stream_chunk(self,text,cancelled):
        if self._worker is not None and self._worker.is_alive():raise RuntimeError('Phonon is still stopping')
        audio=queue.Queue(maxsize=2);done=threading.Event();errors=[]
        self._stop.clear()
        def stopped():return self._stop.is_set() or cancelled()
        @FrameFn
        def callback(pointer,count,user):
            try:
                if stopped():return False
                if not count:return True
                if not pointer or count>self.sample_rate*10:raise ValueError('Invalid Phonon callback size')
                values=np.ctypeslib.as_array(pointer,shape=(count,))
                if not np.isfinite(values).all():raise ValueError('Nonfinite Phonon audio')
                pcm=(np.clip(values,-1.,1.)*32767).astype('<i2').tobytes()
                while not stopped():
                    try:audio.put(pcm,timeout=.025);return not stopped()
                    except queue.Full:pass
                return False
            except BaseException as error:
                errors.append(error);return False
        def produce():
            try:
                result=Result()
                if not self._dll.ptts_speak(self._handle,text.encode('utf-8'),callback,None,ctypes.byref(result)):
                    raise RuntimeError(self._error())
            except BaseException as error:errors.append(error)
            finally:done.set()
        self._worker=threading.Thread(target=produce,name='PhononNative',daemon=True)
        self._worker.start()
        try:
            while not stopped() and (not done.is_set() or not audio.empty()):
                try:pcm=audio.get(timeout=.025)
                except queue.Empty:continue
                if not stopped():yield pcm
            if errors and not stopped():raise errors[0]
        finally:
            self._stop.set();self._worker.join(timeout=10)
            if self._worker.is_alive():raise RuntimeError('Phonon did not stop at its next callback')
            self._worker=None

    def stream(self,text,cancel_check=None,speaker=None):
        if '\0' in text:raise ValueError('NUL in Phonon text')
        cancelled=cancel_check or (lambda:False)
        if cancelled():return
        selected=0 if speaker is None else int(speaker)
        self._select_speaker(selected)
        # Admit the entire plan before emitting partial speech; use the same
        # bounded word/grapheme-aware planner as the other native subroutes.
        for chunk in text_chunks(text,cancel_check=cancelled):
            if cancelled():return
            yield from self._stream_chunk(chunk,cancelled)

    def close(self):
        self._stop.set()
        if self._worker is not None:
            self._worker.join(timeout=10)
            if self._worker.is_alive():raise RuntimeError('Cannot free a running Phonon model')
            self._worker=None
        if self._handle:
            self._dll.ptts_free(self._handle);self._handle=None
        if getattr(self,'_view',None):self._view.cleanup();self._view=None
        if self._dll_dir:
            self._dll_dir.close();self._dll_dir=None
