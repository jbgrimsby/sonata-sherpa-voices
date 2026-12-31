"""Pinned Kale frontend in an isolated, resource-bounded embedded JS context.

QuickJS is confined to one owned thread for its entire lifetime. It exposes no
file, network, subprocess, Python callback, module loader or external bytecode.
User text is a string argument, never source code. GPL-3.0-or-later bridge;
upstream runtime/frontend licences and exact provenance are adjacent.
"""
from concurrent.futures import ThreadPoolExecutor
import base64
import hashlib
import json
from pathlib import Path
import threading
import time
from .g2p_native import Model, FrontendCancelled, check

# These two exact seams are checked only after the complete upstream hash.
# No Python callback is exposed to JS: an owned exception yields a word, the
# same model is evaluated outside JS, and the original lexical lookup resumes.
_BRIDGE='''
globalThis.sonataKaleNextModel=0;
globalThis.sonataKaleAnswers=new Map();
globalThis.sonataKalePending=null;
globalThis.sonataKaleG2p=(m,w)=>{
 const k=JSON.stringify([m,w]);
 if(sonataKaleAnswers.has(k))return sonataKaleAnswers.get(k);
 sonataKalePending=k;throw new Error("SONATA_KALE_NATIVE_YIELD");
};
globalThis.sonataKaleReset=()=>{sonataKaleAnswers.clear();sonataKalePending=null;};
globalThis.sonataKaleGetPending=()=>sonataKalePending;
globalThis.sonataKaleAnswer=(k,v)=>{sonataKaleAnswers.set(k,v);sonataKalePending=null;};
'''

class Frontend:
    def __init__(self,root):
        self.root=Path(root);self._context=self._run=None;self._closed=False
        self._lock=threading.RLock()
        self._executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='KaleFrontend')
        try:self._executor.submit(self._initialize).result()
        except BaseException:self.close();raise

    def _initialize(self):
        here=Path(__file__).resolve().parent
        provenance=json.loads((here/'PROVENANCE.json').read_text('utf-8'))
        for name,digest in [('_quickjs.pyd',provenance['binary']['sha256']),('frontend.js',provenance['frontend']['sha256'])]:
            with (here/name).open('rb') as source:
                if hashlib.file_digest(source,'sha256').hexdigest()!=digest:
                    raise ValueError('Kale bundled frontend/runtime identity mismatch')
        from ._quickjs import Context
        context=self._context=Context()
        context.set_memory_limit(384*1024**2)
        context.set_max_stack_size(256*1024)
        context.set_time_limit(2.)
        source=(here/'frontend.js').read_text('utf-8')
        for old,new in [
            ('      this.outputs = outputs;', '      this.outputs = outputs;this.sonataModelIndex=sonataKaleNextModel++;'),
            ('    phonemes(word) {\n      if (!word || word.length > 24)',
             '    phonemes(word) {\n      return sonataKaleG2p(this.sonataModelIndex,word);\n      if (!word || word.length > 24)')]:
            if source.count(old)!=1:raise ValueError('Kale native arithmetic seam mismatch')
            source=source.replace(old,new,1)
        context.eval(_BRIDGE);context.eval(source)
        # Only fixed trusted wrapper source is evaluated. No user interpolation.
        context.eval('globalThis.sonataKaleInit=(...x)=>kaleFrontEnd.init(...x);'
                     'globalThis.sonataKaleInitGb=(...x)=>kaleFrontEnd.initGb(...x);'
                     'globalThis.sonataKaleRun=(t,a)=>kaleFrontEnd.run(t,a);')
        self._models=[]
        for prefix,name in [('', 'sonataKaleInit'),('en-gb/','sonataKaleInitGb')]:
            directory=self.root/'frontend/words'/prefix
            data=[(directory/n).read_text('utf-8') for n in ('lexicon.tsv','override.public.tsv','terms.tsv')]
            weights=(directory/'g2p.bin').read_bytes();self._models.append(Model(weights))
            data.append(base64.b64encode(weights).decode('ascii'))
            context.get(name)(*data)
        context.set_time_limit(1.)
        self._run=context.get('sonataKaleRun')
        self._reset=context.get('sonataKaleReset');self._pending=context.get('sonataKaleGetPending')
        self._answer=context.get('sonataKaleAnswer')
        if context.eval('sonataKaleNextModel')!=2:raise ValueError('Kale native model binding mismatch')

    def _invoke(self,callback,*args,cancelled=lambda:False):
        deadline=time.monotonic()+1.
        self._reset()
        try:
            while True:
                check(deadline,cancelled)
                self._context.set_time_limit(max(.000001,deadline-time.monotonic()))
                try:return callback(*args)
                except Exception as exc:
                    if 'SONATA_KALE_NATIVE_YIELD' not in str(exc):raise
                    pending=self._pending()
                    if not isinstance(pending,str):raise ValueError('Missing Kale native request') from exc
                    model,word=json.loads(pending)
                    if type(model)is not int or model not in (0,1) or not isinstance(word,str):
                        raise ValueError('Invalid Kale native request') from exc
                    value=self._models[model].phonemes(word,deadline,cancelled)
                    check(deadline,cancelled);self._answer(pending,value)
        finally:
            self._context.set_time_limit(1.);self._reset()

    def _execute(self,text,accent,cancelled):
        try:value=self._invoke(self._run,text,accent,cancelled=cancelled)
        except FrontendCancelled:return []
        if not isinstance(value,str) or len(value)>256*1024:raise ValueError('Kale frontend output budget exceeded')
        result=json.loads(value)
        if not isinstance(result,list) or len(result)>512:raise ValueError('Invalid Kale sentence plan')
        if any(not isinstance(r,dict) or not isinstance(r.get('ipa'),str) or not isinstance(r.get('text'),str) for r in result):
            raise ValueError('Invalid Kale frontend sentence')
        return result

    def __call__(self,text,accent,cancelled=lambda:False):
        if not isinstance(text,str) or len(text)>16384 or '\0' in text:raise ValueError('Kale text budget exceeded')
        if accent not in ('en-us','en-gb'):raise ValueError('Unsupported Kale accent')
        with self._lock:
            if self._closed:raise RuntimeError('Kale frontend is closed')
            return self._executor.submit(self._execute,text,accent,cancelled).result()

    def _destroy(self):
        self._run=None
        self._models=[];self._reset=self._pending=self._answer=None
        self._context=None

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed=True
                self._executor.submit(self._destroy).result()
                self._executor.shutdown(wait=True,cancel_futures=True)
