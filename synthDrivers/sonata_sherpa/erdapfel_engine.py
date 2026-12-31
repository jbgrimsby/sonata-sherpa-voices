"""Erdapfel native CPU graphs with an explicitly alternate Apache Apptor G2P.

Token/style and duration math adapted from apptor's Apache-2.0 web consumer.
No Dizione runtime/data, publisher number normalizer or guessed phoneme IDs.
"""
import builtins
import json
import os
import re
import sys
import types
import uuid

import numpy as np
from lightweight_runtime import Cancelled,bounded_run,pcm,session,verified_profile
from text_boundaries import TextBoundaryError
from apptor_g2p_input import requires_owned_words

IDENTITY='erdapfel-apptor'
# Exact canonical substitutions in pinned Erdapfel src/tiny_voca/text.py.
PHONE_MAP={'r':'ʁ','ɾ':'ʁ','ɑ':'a','ɑː':'aː','ɜ':'ɐ','ɔø':'ɔɪ'}


def map_phone(phone,target):
    result=PHONE_MAP.get(phone,phone)
    if result not in target:raise TextBoundaryError('Unsupported Erdapfel phone: '+phone)
    return result


def duration_plan(ids,duration,phone_ids,limit=2900):
    ids=np.asarray(ids);d=np.asarray(duration,np.float64)
    if ids.ndim!=1 or not np.issubdtype(ids.dtype,np.integer)or len(ids)>500 or np.any((ids<1)|(ids>72)|(ids==4)):
        raise ValueError('Invalid Erdapfel token IDs')
    if d.shape!=(len(ids),2)or not np.isfinite(d).all():raise ValueError('Erdapfel paired duration contract')
    estimates=np.maximum(np.rint(np.expm1(np.clip(d[:,0],0,np.log1p(400)))),1).astype(np.int64)
    repeats=np.where(np.isin(ids,list(phone_ids))|(d[:,1]>0),estimates,0)
    count=int(repeats.sum())
    if not 0<count<=limit:raise TextBoundaryError('Complete Erdapfel frame budget exceeded')
    index=np.repeat(np.arange(len(ids),dtype=np.int64),repeats)
    features=np.empty((count,3),np.float32);at=0
    for n in repeats:
        if n:
            rel=(np.arange(n,dtype=np.float32)+.5)/n
            features[at:at+n]=np.stack((rel,1-rel,np.full(n,np.log1p(n)/4)),axis=1);at+=n
    return repeats,index,features


class ErdapfelEngine:
    sample_rate=24000

    def __init__(self,config_path):
        self.encoder=self.decoder=self.vocoder=self.g2p=None;self.namespace=None
        root,self.config=verified_profile(config_path,IDENTITY)
        try:
            self.meta=json.loads((root/'model.json').read_text('utf8'))
            self.names=self.meta['speakers'];self.symbols=self.meta['symbols'];self.target=set(self.symbols[17:])
            if (self.config.get('catalog_id')!=IDENTITY or self.config.get('language')!='de_AT'
                    or self.meta['sample_rate']!=24000 or self.meta['hop']!=256
                    or len(self.names)!=75 or self.names[-1]!='AT' or len(self.symbols)!=73
                    or self.config['speakers']!={str(i):n for i,n in enumerate(self.names[:-1])}):
                raise ValueError('Erdapfel exact model/voice identity mismatch')
            self.ids={s:i for i,s in enumerate(self.symbols)}
            self.tables=np.fromfile(root/'voices.bin',dtype='<f4').reshape(2,75,192)
            if not np.isfinite(self.tables).all():raise ValueError('Erdapfel voice table nonfinite')
            # Same hash-verified modules as the qualified Apptor model. No init,
            # Dizione import, subprocess phonemizer or global environment change.
            self.namespace='_sonata_erdapfel_'+uuid.uuid4().hex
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
            if self.text.frontend_fingerprint()!='ddefc3ebfe4beeca2af195dc920c207110b07bd5067f225c575a3cdeef02d73f':
                raise ValueError('Erdapfel alternate frontend fingerprint mismatch')
            self.g2p.MODEL=root/'g2p.onnx';state=self.g2p._load()
            # This audited pure rules file has no imports or learned/lexicon data.
            path=root/'reference/austrian.py';rules={};exec(compile(path.read_bytes(),str(path),'exec'),rules)
            self.austrianize=rules['austrianize']
            self.encoder=session(root/'encoder.onnx');self.decoder=session(root/'decoder.onnx');self.vocoder=session(root/'vocoder.onnx')
            for model,inputs,outputs in((self.encoder,{'tokens':'tensor(int64)','stress':'tensor(int64)','style':'tensor(float)'},['hidden','duration']),
                    (self.decoder,{'hidden':'tensor(float)','index':'tensor(int64)','features':'tensor(float)','frame_voice':'tensor(float)','z':'tensor(float)'},['mel','f0','uv']),
                    (self.vocoder,{'mel':'tensor(float)','f0':'tensor(float)','uv':'tensor(float)'},['wave'])):
                if {v.name:v.type for v in model.get_inputs()}!=inputs or [v.name for v in model.get_outputs()]!=outputs:
                    raise ValueError('Erdapfel native graph interface mismatch')
            if [(v.name,v.type)for v in state['session'].get_inputs()]!=[('chars','tensor(int64)')]:raise ValueError('Alternate G2P graph interface')
        except BaseException:self.close();raise

    def plan(self,text,check,options,accent=1.):
        if not isinstance(text,str)or len(text)>8192 or '\0'in text:raise TextBoundaryError('Erdapfel request budget/type')
        if not np.isfinite(accent)or not 0<=accent<=1.6:raise ValueError('Erdapfel accent range')
        if requires_owned_words(text):
            raise TextBoundaryError('Erdapfel requires owned prepared numeric/sign words')
        plans=[];state=self.g2p._state;original=state['session'];allowed=set(state['chars'])
        class BoundedG2P:
            def run(self,names,feeds):
                check();out=original.run(names,feeds,options);check();return out
        state['session']=BoundedG2P()
        try:
            for sentence in re.split(r'(?<=[.!?…])\s+|[\r\n]+',text):
                if not sentence.strip():continue
                symbols=['<bos>'];stress=[0]
                for punctuation,piece in self.text.chunks(self.text.normalize_text(sentence)):
                    check()
                    if punctuation:
                        if piece not in self.ids:raise TextBoundaryError('Unsupported Erdapfel punctuation')
                        if symbols[-1]!=piece:symbols.append(piece);stress.append(0)
                        continue
                    if any(c not in allowed for c in piece if not c.isspace()):raise TextBoundaryError('Unsupported Erdapfel G2P character')
                    words=self.g2p.words(piece,austrian=False)
                    if len(words)!=len(piece.split()):raise TextBoundaryError('Alternate G2P lost a word')
                    for word in words:
                        if symbols[-1]in self.target:symbols.append('<sp>');stress.append(0)
                        for phone,level in word:
                            # Only explicit reviewed source inventory/fallback;
                            # no diacritic stripping, empty mapping or guessed split.
                            canonical=(phone,)if phone in self.text.PHONE_SET else self.text.FALLBACK.get(phone)
                            if not canonical or level not in(0,1,2):raise TextBoundaryError('Unsupported atomic Apptor phone: '+phone)
                            mapped=[map_phone(p,self.target)for p in canonical]
                            carrier=next((i for i,p in enumerate(canonical)if p in self.text.VOWEL_SET),0)
                            for i,p in enumerate(mapped):symbols.append(p);stress.append(level if i==carrier else 0)
                symbols.append('<eos>');stress.append(0)
                if not any(s in self.target for s in symbols)or not 2<len(symbols)<=500:
                    raise TextBoundaryError('No Erdapfel phones/token budget exceeded')
                if accent>=.5:symbols=self.austrianize(symbols,stress,self.target)
                plans.append(dict(symbols=symbols,ids=[self.ids[s]for s in symbols],stress=stress))
        finally:state['session']=original
        return plans

    def styles(self,speaker,accent=1.):
        if isinstance(speaker,bool)or not isinstance(speaker,(int,np.integer))or not 0<=speaker<74:
            raise ValueError('Unknown Erdapfel speaker;AT is style only')
        if not np.isfinite(accent)or not 0<=accent<=1.6:raise ValueError('Erdapfel accent range')
        return self.tables[0,speaker]+np.float32(accent)*(self.tables[0,74]-self.tables[0,speaker]),self.tables[1,speaker].copy()

    def stream(self,text,cancel_check=None,speaker=None):
        stopped=cancel_check or(lambda:False);speaker=self.names.index('m10')if speaker is None else speaker
        style,voice=self.styles(speaker)
        if stopped():return
        try:
            with bounded_run(stopped)as(options,check):
                plans=self.plan(text,check,options);encoded=[]
                # Validate EVERY expansion before any PCM, never clip at2900.
                for p in plans:
                    check();hidden,duration=self.encoder.run(None,dict(tokens=np.array([p['ids']],np.int64),stress=np.array([p['stress']],np.int64),style=style[None]),options)
                    if hidden.shape!=(1,len(p['ids']),192)or not np.isfinite(hidden).all():raise ValueError('Erdapfel hidden contract')
                    _,index,features=duration_plan(p['ids'],duration[0],self.meta['phone_ids'])
                    encoded.append((hidden,index,features))
                for hidden,index,features in encoded:
                    check();frames=len(index)
                    # Request-local reproducible Gaussian;not a claim to match
                    # JavaScript Mulberry32 or the stochastic native vocoder.
                    z=np.random.default_rng(1234).standard_normal((1,8,frames)).astype(np.float32)
                    mel,f0,uv=self.decoder.run(None,dict(hidden=hidden,index=index[None],features=features[None],frame_voice=voice[None],z=z),options)
                    if mel.shape!=(1,frames,80)or f0.shape!=(1,frames)or uv.shape!=(1,frames)or not all(np.isfinite(v).all()for v in(mel,f0,uv)):
                        raise ValueError('Erdapfel decoder contract')
                    audio=self.vocoder.run(None,dict(mel=mel,f0=f0,uv=uv),options)[0];check()
                    if audio.shape!=(1,frames*256)or not np.isfinite(audio).all():raise ValueError('Erdapfel vocoder contract')
                    values=np.asarray(audio[0],np.float32);peak=float(np.max(np.abs(values)))
                    if peak>1e-6:values=values*np.float32(.92/peak)
                    converted=pcm(values)
                    for at in range(0,len(converted),4096):check();yield converted[at:at+4096]
        except Cancelled:return

    def close(self):
        self.encoder=self.decoder=self.vocoder=None
        if self.g2p is not None:self.g2p._state.clear();self.g2p=None
        if self.namespace:
            for name in list(sys.modules):
                if name==self.namespace or name.startswith(self.namespace+'.'):del sys.modules[name]
            self.namespace=None
