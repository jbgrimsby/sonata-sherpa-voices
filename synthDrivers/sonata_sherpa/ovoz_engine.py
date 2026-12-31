"""Pinned Ovoz CPU runtime;no model downloads or second numeric conversion.

Apache2publisher frontend retained intact on disk. At evaluation,one exact
source adaptation removes its unconditional numeral pass. No user source is
evaluated. Existing bounded embedded JS lifetime and ORT CPU are reused.
"""
import hashlib
import json
from pathlib import Path
import re
import threading
import numpy as np
import onnxruntime as ort
from _kale import Frontend as _ThreadedFrontend
from ovoz_profile import profile,verify
from text_boundaries import TextBoundaryError

SOURCE_CALL='text = spoken(canonical(text));'
ADAPTED_CALL='text = canonical(text); // Sonata owns numerical preparation.'


class OvozFrontend(_ThreadedFrontend):
    def _initialize(self):
        here=Path(__file__).resolve().parent/'_kale'
        provenance=json.loads((here/'PROVENANCE.json').read_text('utf8'))
        if hashlib.sha256((here/'_quickjs.pyd').read_bytes()).hexdigest()!=provenance['binary']['sha256']:
            raise ValueError('Ovoz embedded runtime identity mismatch')
        from _kale._quickjs import Context
        source=(self.root/'uz-frontend.mjs').read_text('utf8')
        if source.count(SOURCE_CALL)!=1:raise ValueError('Ovoz numerical-owner source mismatch')
        source=source.replace(SOURCE_CALL,ADAPTED_CALL)
        source=re.sub(r'^export ','',source,flags=re.M)
        context=self._context=Context()
        context.set_memory_limit(64*1024**2);context.set_max_stack_size(256*1024);context.set_time_limit(2.)
        context.eval(source)
        context.eval('globalThis.sonataOvoz=(t)=>{let p;try{p=phonemize(t);}catch(e){'
                     'if(e.name==="ValueError"&&e.message==="the text has nothing to pronounce")p=null;else throw e;}'
                     'return JSON.stringify({normalized:normalizeText(t),phones:p});};'
                     'globalThis.sonataOvozSymbols=()=>JSON.stringify(SYMBOLS);')
        cfg=json.loads((self.root/'model.json').read_text('utf8'))
        if json.loads(context.get('sonataOvozSymbols')())!=cfg['symbols']:
            raise ValueError('Ovoz frontend token identity mismatch')
        self._run=context.get('sonataOvoz')

    def _execute(self,text):
        result=self._run(text)
        if not isinstance(result,str) or len(result)>256*1024:
            raise ValueError('Ovoz frontend output budget exceeded')
        value=json.loads(result)
        if not isinstance(value,dict) or set(value)!= {'normalized','phones'}:
            raise ValueError('Invalid Ovoz frontend result')
        return value

    def __call__(self,text):
        if not isinstance(text,str) or len(text)>16384 or '\0' in text:
            raise TextBoundaryError('Ovoz text budget exceeded')
        if any(c.isdecimal() for c in text) or any(c in text for c in '+−%‰'):
            raise TextBoundaryError('Ovoz requires owned prepared numeric/sign words')
        with self._lock:
            if self._closed:raise RuntimeError('Ovoz frontend is closed')
            return self._executor.submit(self._execute,text).result()


class OvozEngine:
    sample_rate=24000

    def __init__(self,config_path):
        self.session=self.frontend=None
        path=Path(config_path).resolve();config=json.loads(path.read_text('utf8'));expected=profile()
        for key in ('catalog_id','engine','pipeline','model','model_revision','language','speakers','default_speaker','sample_rate','components'):
            if config.get(key)!=expected[key]:raise ValueError('Ovoz selected profile mismatch: '+key)
        root=path.parent;verify(root);self.config=json.loads((root/'model.json').read_text('utf8'))
        if self.config['voices']!=['ovoz'] or self.config['sample_rate']!=24000:
            raise ValueError('Ovoz speaker/audio schema mismatch')
        try:
            self.frontend=OvozFrontend(root)
            options=ort.SessionOptions();options.intra_op_num_threads=options.inter_op_num_threads=1
            options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
            self.session=ort.InferenceSession(str(root/'model.onnx'),options,providers=['CPUExecutionProvider'])
            types={'tokens':'tensor(int64)','stress':'tensor(int64)','voice':'tensor(int64)',
                   'speed':'tensor(float)','pitch_shift':'tensor(float)','pitch_range':'tensor(float)'}
            if {i.name:i.type for i in self.session.get_inputs()}!=types:
                raise ValueError('Ovoz ONNX input schema mismatch')
            if [o.name for o in self.session.get_outputs()]!=['audio','durations']:
                raise ValueError('Ovoz ONNX output schema mismatch')
        except BaseException:self.close();raise

    def plan(self,text):
        if not isinstance(text,str) or len(text)>16384:
            raise TextBoundaryError('Ovoz request budget exceeded')
        rows=[]
        for piece in re.split(r'(?<=[.!?…])\s+|[\r\n]+',text):
            if not piece.strip():continue
            row=self.frontend(piece);p=row['phones']
            if p is None:continue
            if (p['unknown'] or len(p['ids'])>self.config['max_tokens'] or
                    len(p['ids'])!=len(p['stress']) or
                    p['ids']!=[self.config['symbols'].index(x) for x in p['symbols']]):
                raise TextBoundaryError('Ovoz unknown phone or token budget/identity')
            if len(p['ids'])>2:rows.append(row)
        return rows

    def stream(self,text,cancel_check=None,speaker=None):
        if speaker is not None and int(speaker)!=0:raise ValueError('Ovoz has only publisher speaker zero')
        cancelled=cancel_check or (lambda:False)
        if cancelled():return
        plans=self.plan(text);options=ort.RunOptions();finished=threading.Event()
        def watch():
            while not finished.wait(.005):
                if cancelled():options.terminate=True;return
        watcher=threading.Thread(target=watch,name='OvozCancel',daemon=True);watcher.start()
        try:
            for row in plans:
                if cancelled():return
                p=row['phones'];one=lambda x:np.array([x],np.float32)
                feed=dict(tokens=np.array([p['ids']],np.int64),stress=np.array([p['stress']],np.int64),
                          voice=np.array([0],np.int64),speed=one(1.),pitch_shift=one(0.),pitch_range=one(1.))
                try:audio,durations=self.session.run(None,feed,options)
                except Exception:
                    if cancelled():return
                    raise
                if cancelled():return
                if (audio.ndim!=2 or audio.shape[0]!=1 or not 0<audio.size<=3000*256 or
                        durations.shape!=(1,len(p['ids'])) or not np.isfinite(audio).all() or
                        not np.isfinite(durations).all() or (durations<0).any() or
                        (durations>self.config['max_frames']).any()):
                    raise ValueError('Ovoz output contract mismatch')
                frames=int(durations.sum())
                if frames>self.config['max_frames'] or audio.size!=frames*self.config['hop']:
                    raise ValueError('Ovoz frame budget or complete-duration mismatch')
                samples=np.asarray(audio[0],np.float32)
                scale=min(1.,.99/max(float(np.max(np.abs(samples))),1e-12))
                pcm=(samples*scale*32767).astype('<i2')
                for start in range(0,len(pcm),2048):
                    if cancelled():return
                    yield pcm[start:start+2048].tobytes()
        finally:finished.set();watcher.join()

    def close(self):
        if self.frontend is not None:self.frontend.close()
        self.session=self.frontend=None
