"""Exact Linnet 0.4 C ABI; prepared text in, bounded PCM out, no hidden retry."""
import ctypes as C
import hashlib
import json
from pathlib import Path
import threading

import sonata_linnet as contract


class LinnetError(RuntimeError):
    def __init__(self,message,code='linnet_native_error'):
        super().__init__(message)
        self.linnet_error_code=code


class Params(C.Structure):
    _fields_=[('temp',C.c_float),('cfg',C.c_float),('eos_threshold',C.c_float),
              ('max_frames',C.c_uint32),('seed',C.c_uint64),('normalize',C.c_int),
              ('allow_digits_passthrough',C.c_int)]


class LinnetEngine:
    def __init__(self,config_path):
        self.root=Path(config_path).resolve().parent
        self.config=json.loads(Path(config_path).read_text('utf8'))
        self.language=contract.validate(self.config)
        contract.verify(self.root,self.language)
        self.model=C.c_void_p();self.voices={};self._lock=threading.RLock();self.lib=None
        dll=Path(__file__).with_name('_linnet04')/'linnet_tts.dll'
        with dll.open('rb')as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        if dll.stat().st_size!=contract.DATA['runtime']['bytes']or digest!=contract.DATA['runtime']['sha256']:
            raise ValueError('Linnet runtime identity mismatch')
        self.lib=C.CDLL(str(dll))
        specs={'version':([],C.c_char_p),'last_error':([],C.c_char_p),
            'model_load':([C.c_char_p,C.c_char_p,C.POINTER(C.c_void_p)],C.c_int),
            'model_free':([C.c_void_p],None),'model_language':([C.c_void_p],C.c_char_p),
            'sample_rate':([C.c_void_p],C.c_uint32),'samples_per_step':([C.c_void_p],C.c_size_t),
            'set_threads':([C.c_void_p,C.c_int],C.c_int),'default_params':([C.c_void_p,C.POINTER(Params)],None),
            'voice_load':([C.c_char_p,C.POINTER(C.c_void_p)],C.c_int),
            'voice_prepare':([C.c_void_p,C.c_void_p],C.c_int),'voice_free':([C.c_void_p],None),
            'session_new':([C.c_void_p,C.c_void_p,C.POINTER(Params),C.POINTER(C.c_void_p)],C.c_int),
            'session_prime':([C.c_void_p,C.c_char_p],C.c_int),
            'session_step':([C.c_void_p,C.POINTER(C.c_float),C.c_size_t,C.POINTER(C.c_size_t)],C.c_int),
            'session_free':([C.c_void_p],None)}
        for name,(args,result)in specs.items():
            fn=getattr(self.lib,'linnet_'+name);fn.argtypes=args;fn.restype=result
        if self.lib.linnet_version()!=b'0.4.0'or C.sizeof(Params)!=32:
            raise ValueError('Linnet runtime ABI mismatch')
        try:
            self.check(self.lib.linnet_model_load(str(self.root/self.config['model']).encode('utf8'),
                str(self.root/'tokenizer.model').encode('utf8'),C.byref(self.model)))
            if self.lib.linnet_model_language(self.model)!=self.language.encode():
                raise ValueError('Linnet model language mismatch')
            self.sample_rate=self.lib.linnet_sample_rate(self.model)
            if self.sample_rate!=24000 or self.lib.linnet_samples_per_step(self.model)!=1920:
                raise ValueError('Linnet PCM contract mismatch')
            self.check(self.lib.linnet_set_threads(self.model,2))
            params=Params();self.lib.linnet_default_params(self.model,C.byref(params))
            if (params.cfg!=1 or params.eos_threshold!=-1 or params.max_frames!=300
                    or params.normalize!=1 or abs(params.temp-.3)>.0001):
                raise ValueError('Linnet model-aware defaults mismatch')
        except BaseException:
            self.close();raise

    def check(self,status,code='linnet_native_error'):
        if status:
            message=self.lib.linnet_last_error()or b'Native Linnet call failed'
            raise LinnetError(message.decode('utf8','replace'),code)

    def stream(self,text,cancel_check=None,speaker=None):
        import numpy as np
        if not isinstance(text,str):raise LinnetError('Linnet requires text','linnet_input_error')
        if not text.strip():return
        # An owned resource bound,not an asserted publisher token limit. Normal
        # long reading is split word-safely in ModelHost before this call.
        if '\0'in text or len(text.encode('utf8'))>4096:
            raise LinnetError('Linnet input exceeds the owned request boundary','linnet_input_error')
        key=str(self.config['default_speaker']if speaker is None else speaker)
        if key not in self.config['speaker_files']:
            raise LinnetError('Unknown explicit Linnet speaker','linnet_speaker_error')
        def cancelled():return bool(cancel_check and cancel_check())
        with self._lock:
            if cancelled():return
            if not self.model.value:raise LinnetError('Linnet model is closed')
            voice=self.voices.get(key)
            if voice is None:
                voice=C.c_void_p()
                self.check(self.lib.linnet_voice_load(str(self.root/self.config['speaker_files'][key]).encode('utf8'),C.byref(voice)), 'linnet_speaker_error')
                try:self.check(self.lib.linnet_voice_prepare(self.model,voice),'linnet_speaker_error')
                except BaseException:self.lib.linnet_voice_free(voice);raise
                self.voices[key]=voice
            params=Params();self.lib.linnet_default_params(self.model,C.byref(params));params.normalize=0
            session=C.c_void_p()
            self.check(self.lib.linnet_session_new(self.model,voice,C.byref(params),C.byref(session)))
            frames=0;terminal=False
            try:
                if cancelled():return
                status=self.lib.linnet_session_prime(session,text.encode('utf8'))
                if cancelled():return
                self.check(status,'linnet_input_error')
                block=(C.c_float*1920)();count=C.c_size_t()
                while not cancelled():
                    status=self.lib.linnet_session_step(session,block,1920,C.byref(count))
                    if cancelled():return
                    self.check(status)
                    if not count.value:
                        if not frames:raise LinnetError('Linnet ended before producing speech','linnet_empty_audio')
                        if not terminal:raise LinnetError('Linnet ended without terminal padding')
                        return
                    # Pinned session.rs:1200first,1920later;720zero-sample tail.
                    # Count speech frames,not terminal padding. The C API alone
                    # otherwise conflates EOS and reaching max_frames.
                    data=np.ctypeslib.as_array(block)[:count.value]
                    if count.value not in (1200,1920,720)or not np.isfinite(data).all():
                        raise LinnetError('Invalid Linnet PCM chunk')
                    if count.value==720:
                        if not frames or terminal or np.any(data):raise LinnetError('Invalid Linnet terminal padding')
                        terminal=True
                    else:
                        if terminal:raise LinnetError('Linnet emitted audio after terminal padding')
                        if count.value!=(1200 if not frames else 1920):raise LinnetError('Invalid Linnet chunk order')
                        frames+=1
                    yield (np.clip(data,-1,1)*32767).astype('<i2').tobytes()
                    if cancelled():return
                    if frames>=params.max_frames:
                        raise LinnetError('Linnet reached its frame limit; speech is incomplete','linnet_frame_cap')
            finally:
                self.lib.linnet_session_free(session)

    def close(self):
        with self._lock:
            if self.lib is not None:
                for voice in self.voices.values():self.lib.linnet_voice_free(voice)
                self.voices.clear()
                if self.model.value:self.lib.linnet_model_free(self.model);self.model=C.c_void_p()
