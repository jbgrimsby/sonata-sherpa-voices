"""Exact Austrian learned G2P/acoustic pair; Sonata owns numeric preparation.

Reviewed publisher modules remain unchanged and hash checked. No package init,
subprocess phonemizer, unconditional number/date/math pass or optional Vocos.
"""
import builtins
import json
import os
from pathlib import Path
import re
import sys
import types
import uuid

import numpy as np
from lightweight_runtime import Cancelled,bounded_run,pcm,session,verified_profile
from text_boundaries import TextBoundaryError
from apptor_g2p_input import requires_owned_words


class ApptorAustrianEngine:
    sample_rate=24000

    def __init__(self,config_path):
        self.tts=self.g2p=None;self.namespace=None
        root,self.config=verified_profile(config_path,'apptor-tiny-tts-at')
        try:
            if (self.config.get('catalog_id')!='apptor-tiny-tts-at'or self.config.get('language')!='de_AT'
                    or self.config.get('speakers')!={'0':'F2','1':'M2'}):
                raise ValueError('Austrian selected profile identity mismatch')
            self.meta=json.loads((root/'model.json').read_text('utf8'))
            self.g2p_meta=json.loads((root/'g2p.json').read_text('utf8'))
            if self.meta['sample_rate']!=24000 or self.meta['voices']!=['F2','M2','AT']or self.meta['accent_style']!='AT':
                raise ValueError('Austrian voice/style contract mismatch')
            self.namespace='_sonata_apptor_at_'+uuid.uuid4().hex
            package=types.ModuleType(self.namespace);package.__path__=[str(root/'frontend')];sys.modules[self.namespace]=package
            environment=dict(os.environ,TINY_VOCA_FRONTEND='espeak',APPTOR_G2P_MODEL=str(root/'g2p.onnx'))
            real_import=builtins.__import__;private_os=types.SimpleNamespace(environ=environment)
            def local_import(name,*args,**kwargs):return private_os if name=='os'else real_import(name,*args,**kwargs)
            for leaf in('text','g2p_de'):
                name=self.namespace+'.'+leaf;path=root/'frontend'/(leaf+'.py')
                module=types.ModuleType(name);module.__file__=str(path);module.__package__=self.namespace
                module.__dict__['__builtins__']={**vars(builtins),'__import__':local_import};sys.modules[name]=module
                exec(compile(path.read_bytes(),str(path),'exec'),module.__dict__)
                if leaf=='text':self.text=module
                else:self.g2p=module
            if (self.text.frontend_fingerprint()!=self.meta['frontend_fingerprint']
                    or list(self.text.SYMBOLS)!=self.meta['symbols']or self.g2p_meta['blank']!=len(self.g2p_meta['units'])):
                raise ValueError('Austrian exact frontend fingerprint/token mismatch')
            self.g2p.MODEL=root/'g2p.onnx';state=self.g2p._load()
            self.tts=session(root/'model.onnx')
            types_expected={k:'tensor(int64)'for k in('tokens','stress','voice')}
            types_expected.update({k:'tensor(float)'for k in('speed','pitch_shift','pitch_range','accent')})
            if ({i.name:i.type for i in self.tts.get_inputs()}!=types_expected
                    or [o.name for o in self.tts.get_outputs()]!=['audio','durations']
                    or [(i.name,i.type)for i in state['session'].get_inputs()]!=[('chars','tensor(int64)')]):
                raise ValueError('Austrian learned graph input/output mismatch')
        except BaseException:self.close();raise

    def plan(self,text,check,options):
        if not isinstance(text,str)or len(text)>8192 or'\0'in text:raise TextBoundaryError('Austrian request budget/type')
        # Surviving numbers/signs retain the driver's existing request-local
        # fallback. Never run publisher normalize_de/prepare a second time.
        if requires_owned_words(text):
            raise TextBoundaryError('Austrian requires owned prepared numeric/sign words')
        plans=[];state=self.g2p._state;original=state['session'];allowed=set(state['chars'])
        class BoundedG2P:
            def run(self,names,feeds):
                check();out=original.run(names,feeds,options);check();return out
        state['session']=BoundedG2P()
        try:
            for sentence in re.split(r'(?<=[.!?…])\s+|[\r\n]+',text):
                if not any(c.isalnum()for c in sentence):continue
                pieces=[]
                for punctuation,piece in self.text.chunks(self.text.normalize_text(sentence)):
                    check()
                    if punctuation:pieces.append((True,piece));continue
                    if any(c not in allowed for c in piece if not c.isspace()):
                        raise TextBoundaryError('Unsupported Austrian G2P character')
                    words=self.g2p.words(piece,austrian=True)
                    if len(words)!=len(piece.split()):raise TextBoundaryError('Austrian G2P dropped a word')
                    pieces.append((False,words))
                phones=self.text.tokenize(pieces)
                if (phones.unknown or not 2<len(phones.ids)<=self.meta['max_tokens']
                        or len(phones.ids)!=len(phones.stress)):
                    raise TextBoundaryError('Unsupported Austrian phones/token budget')
                plans.append(phones)
        finally:state['session']=original
        return plans

    def stream(self,text,cancel_check=None,speaker=None):
        stopped=cancel_check or(lambda:False);speaker=0 if speaker is None else int(speaker)
        if speaker not in(0,1):raise ValueError('Austrian AT is a style,not a speaker')
        if stopped():return
        try:
            with bounded_run(stopped)as(options,check):
                plans=self.plan(text,check,options)  # Admit whole helper chunk before first PCM.
                for phones in plans:
                    check();one=lambda n:np.array([n],np.float32)
                    feed=dict(tokens=np.array([phones.ids],np.int64),stress=np.array([phones.stress],np.int64),
                        voice=np.array([speaker],np.int64),speed=one(1.),pitch_shift=one(0.),pitch_range=one(1.),accent=one(1.))
                    audio,durations=self.tts.run(['audio','durations'],feed,options);check()
                    if (audio.ndim!=2 or audio.shape[0]!=1 or not 0<audio.size<=self.meta['max_frames']*256
                            or durations.shape!=(1,len(phones.ids))or(durations<0).any()
                            or not np.isfinite(audio).all()or int(durations.sum())*256!=audio.size):
                        raise ValueError('Austrian audio/duration contract mismatch')
                    values=np.asarray(audio[0],np.float32)
                    values=values*min(1.,.95/max(float(np.max(np.abs(values))),1e-12))
                    converted=pcm(values)
                    for at in range(0,len(converted),4096):check();yield converted[at:at+4096]
        except Cancelled:return

    def close(self):
        self.tts=None
        if self.g2p is not None:self.g2p._state.clear();self.g2p=None
        if self.namespace:
            for name in list(sys.modules):
                if name==self.namespace or name.startswith(self.namespace+'.'):del sys.modules[name]
            self.namespace=None
