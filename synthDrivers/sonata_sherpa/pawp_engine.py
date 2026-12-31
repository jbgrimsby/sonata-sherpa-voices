"""Exact Nepali PAWP CPU streaming in Sonata's existing helper.

No Torch, downloads, authored phones, numeral grammar, cropping or global
frontend namespace. Driver-prepared words and observed policy remain upstream.
"""
import json
from pathlib import Path
import re
import threading
import numpy as np
import onnxruntime as ort
from pawp_profile import profile,verify
from piper_hebrew_engine import text_chunks,_session_options
from text_boundaries import TextBoundaryError
from _pawp.pawp_tts.application.frontend_service import PhonemizeUtteranceUseCase
from _pawp.pawp_tts.infrastructure.frontend.nepali_adapter import NepaliRuleG2PAdapter
from _pawp.streaming import _expand_frames_numpy,_stream_frame_windows

_INPUT=re.compile(r'[\s\u0900-\u097f,.?!:\-–—]*\Z')
_ENC={'phoneme_ids':'tensor(int64)','lang_ids':'tensor(int64)',
      'stress_ids':'tensor(int64)','boundary_flags':'tensor(float)'}


class _EnglishUnavailable:
    def normalize(self,text):raise TextBoundaryError('PAWP Nepali requires driver-prepared Nepali text')
    def phonemize(self,text):raise TextBoundaryError('Separate PAWP English graph is not offered')


class PawpEngine:
    sample_rate=24000

    def __init__(self,config_path):
        self.encoder=self.decoder=self.frontend=None
        path=Path(config_path).resolve();config=json.loads(path.read_text('utf-8'))
        expected=profile()
        for key in ('catalog_id','engine','pipeline','model','model_revision','language',
                    'speakers','default_speaker','sample_rate','components'):
            if config.get(key)!=expected[key]:raise ValueError('PAWP selected profile mismatch: '+key)
        root=path.parent;verify(root)
        self.frontend=PhonemizeUtteranceUseCase(_EnglishUnavailable(),NepaliRuleG2PAdapter(
            lexicon_path=root/'data/lexicon/ne_lexicon_v1/ne_lexicon.tsv',
            heteronyms_path=root/'data/lexicon/ne_lexicon_v1/ne_heteronyms.tsv'))
        with np.load(root/'onnx/pawp_ne_progress.npz',allow_pickle=False) as data:
            self.weight=data['weight'].copy();self.bias=data['bias'].copy()
        if (self.weight.shape!=(128,2) or self.bias.shape!=(128,)
                or self.weight.dtype!=np.float32 or self.bias.dtype!=np.float32
                or not np.isfinite(self.weight).all() or not np.isfinite(self.bias).all()):
            raise ValueError('Invalid PAWP progress weights')
        self.window=np.hanning(1025)[:-1].astype(np.float32)
        try:
            options=_session_options()
            self.encoder=ort.InferenceSession(str(root/expected['model']),options,providers=['CPUExecutionProvider'])
            self.decoder=ort.InferenceSession(str(root/'onnx/pawp_ne_frame_decoder.onnx'),options,providers=['CPUExecutionProvider'])
            if {i.name:i.type for i in self.encoder.get_inputs()}!=_ENC:
                raise ValueError('PAWP encoder input mismatch')
            if [o.name for o in self.encoder.get_outputs()]!=['enc_h','durations']:
                raise ValueError('PAWP encoder output mismatch')
            if {i.name:i.type for i in self.decoder.get_inputs()}!={'frame_h':'tensor(float)'}:
                raise ValueError('PAWP decoder input mismatch')
            if [o.name for o in self.decoder.get_outputs()]!=['mel','real_spec','imag_spec']:
                raise ValueError('PAWP decoder output mismatch')
        except BaseException:self.close();raise

    def plan(self,text,cancelled=lambda:False):
        if not isinstance(text,str) or len(text)>16384 or not _INPUT.fullmatch(text):
            raise TextBoundaryError('PAWP Nepali input is unsupported or beyond text budget')
        if any(ch.isdecimal() for ch in text):
            raise TextBoundaryError('PAWP requires already prepared numeral words')
        plans=[]
        # Admit all word/grapheme-safe chunks before any PCM can be emitted.
        for chunk in text_chunks(text,cancel_check=cancelled):
            if cancelled():return []
            sequence=self.frontend.execute(chunk);tokens=sequence.tokens
            if len(tokens)>1024 or any(t.token_id==3 for t in tokens):
                raise TextBoundaryError('PAWP unknown phoneme or token budget')
            if any(t.language.value not in ('shared','ne') for t in tokens):
                raise TextBoundaryError('PAWP Nepali graph cannot accept another language')
            if len(tokens)<=2:continue
            plans.append(dict(phoneme_ids=np.array([sequence.token_ids],np.int64),
                lang_ids=np.array([[0 if t.language.value=='shared' else 2 for t in tokens]],np.int64),
                stress_ids=np.array([[min(t.stress,3) for t in tokens]],np.int64),
                boundary_flags=np.array([[[float(t.is_word_start),float(t.is_word_end),
                    float(t.is_syllable_start),float(t.is_phrase_break)] for t in tokens]],np.float32)))
        return plans

    def stream(self,text,cancel_check=None,speaker=None):
        if speaker is not None and int(speaker)!=0:raise ValueError('PAWP has one target speaker')
        cancelled=cancel_check or (lambda:False)
        if cancelled():return
        plans=self.plan(text,cancelled)
        options=ort.RunOptions();finished=threading.Event()
        def watch():
            while not finished.wait(.005):
                if cancelled():options.terminate=True;return
        watcher=threading.Thread(target=watch,name='PawpCancel',daemon=True);watcher.start()
        try:
            for inputs in plans:
                if cancelled():return
                try:
                    hidden,durations=self.encoder.run(None,inputs,options)
                    n=inputs['phoneme_ids'].shape[1]
                    if (hidden.shape!=(1,n,128) or durations.shape!=(1,n)
                            or not np.isfinite(hidden).all() or not np.isfinite(durations).all()
                            or (durations<0).any() or (durations>12000).any()):
                        raise ValueError('Invalid PAWP duration/hidden output')
                    count=int(np.maximum(np.round(durations[0]).astype(np.int64),1).sum())
                    if count>12000:raise ValueError('PAWP frame budget exceeded')
                    if cancelled():return
                    frames=_expand_frames_numpy(hidden,durations,self.weight,self.bias)
                    def decode(start,end):
                        if cancelled():return np.zeros((513,end-start),np.float32),np.zeros((513,end-start),np.float32)
                        _,real,imag=self.decoder.run(None,{'frame_h':frames[:,start:end,:].astype(np.float32)},options)
                        if (real.shape!=(1,513,end-start) or imag.shape!=real.shape
                                or not np.isfinite(real).all() or not np.isfinite(imag).all()):
                            raise ValueError('Invalid PAWP spectrum')
                        return real[0],imag[0]
                    for audio in _stream_frame_windows(count,3,16,24,11,1024,240,self.window,decode):
                        if cancelled():return
                        if audio.ndim!=1 or len(audio)>48000 or not np.isfinite(audio).all():
                            raise ValueError('Invalid PAWP PCM chunk')
                        yield (np.clip(audio,-1,1)*32767).astype('<i2').tobytes()
                except Exception:
                    if cancelled():return
                    raise
        finally:finished.set();watcher.join()

    def close(self):
        self.encoder=self.decoder=self.frontend=None
