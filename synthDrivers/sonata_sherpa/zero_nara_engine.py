"""Scoped Zero/Nara split ONNX adapter;no network,model install or broad normalizer.

Pronunciation/graph contracts: amkyawdev/zero-onnx-myanmar f77a85b22aee74ee53d48222334ac49585b4d9c8,
Apache-2.0. See _zero_nara/NOTICE and SONATA-NOTICE.txt. Only the explicitly
pinned Htet Myat profile is qualified here;not a generic Kokoro replacement.
"""
import hashlib
import json
from pathlib import Path
import re
import threading

import numpy as np
import onnxruntime as ort

from _zero_nara.g2p_my import g2p,load_lexicon,load_mined
from _zero_nara.char_map import syl_to_chars
from ipa_frontend import IPAFrontend
from piper_hebrew_engine import _session_options
from text_boundaries import TextBoundaryError,safe_cut

REVISION='f77a85b22aee74ee53d48222334ac49585b4d9c8'
ASSETS={
 'encoder.onnx':(78268090,'c9ddd2726904c91a56f3dc9bb43bbf3e75a6f472a820e4e61db4e25af617b5bd'),
 'decoder.onnx':(111686677,'408df3eb84f516d27a2a09d416572ca58712412148c5fd2fd403df225c727f48'),
 'metadata.json':(46300,'4f9d724b894d9ad17f055361b465addf4a2b6f20c0b63ae9592a6665015c5c2f'),
}
# Exact lexical digit forms from the same reviewed frontend/my_numbers.py.
# No cardinal/date/price/URL/email/name guessing, or letter-wa -> zero repair.
_DIGITS=('သုည','တစ်','နှစ်','သုံး','လေး','ငါး','ခြောက်','ခုနစ်','ရှစ်','ကိုး')
_NATIVE_DIGITS='၀၁၂၃၄၅၆၇၈၉'
_LATIN_RUN=re.compile("[A-Za-z][A-Za-z'’ .-]*[A-Za-z]|[A-Za-z]")
_SENTENCES=re.compile(r'(?<=[။!?…])\s*|(?<=\.)\s+')


def verify(root):
    root=Path(root).resolve()
    for name,(size,digest)in ASSETS.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root)or not path.is_file()or path.stat().st_size!=size:
            raise ValueError('Missing or invalid Zero/Nara asset: '+name)
        with path.open('rb')as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:
                raise ValueError('Zero/Nara checksum mismatch: '+name)


class ZeroFrontend:
    def __init__(self,vocab,english):
        self.vocab=vocab;self.english=english
        self.lex=load_lexicon();self.mined=load_mined()

    def phones(self,text):
        # Lexical digit-by-digit only:retain leading zeros/IDs,never infer totals.
        text=''.join((' '+_DIGITS[int(c)]+' ')if c in '0123456789'else
                     (' '+_DIGITS[_NATIVE_DIGITS.index(c)]+' ')if c in _NATIVE_DIGITS else c for c in text)
        text=_LATIN_RUN.sub(lambda m:self.english(m.group()).replace('̩',''),text)
        phon,errors=g2p(text,self.lex,self.mined)
        if errors:
            raise TextBoundaryError('Zero/Nara cannot parse a complete Burmese syllable')
        result=[]
        for tok in phon.split():
            try:result.append(syl_to_chars(tok)if '-'in tok else tok)
            except (KeyError,IndexError)as error:
                raise TextBoundaryError('Zero/Nara has no complete syllable mapping')from error
        phones=' '.join(result)
        if any(c not in self.vocab for c in phones):
            raise TextBoundaryError('Zero/Nara received unsupported text/phonemes')
        return phones

    def plan(self,text):
        if not isinstance(text,str)or len(text)>8192 or '\0'in text:
            raise TextBoundaryError('Zero/Nara input budget or type is invalid')
        if not any(c.isalpha()or c.isnumeric()for c in text):
            # Detached combining marks are unsupported,not intentional silence.
            if any(not c.isspace()and c not in self.vocab for c in text):
                raise TextBoundaryError('Zero/Nara cannot name a detached sign')
            return []
        planned=[]
        for sentence in _SENTENCES.split(text):
            while sentence:
                cut=safe_cut(sentence,180)
                part,sentence=sentence[:cut],sentence[cut:].lstrip()
                if not part.strip():continue
                phones=self.phones(part)
                ids=[self.vocab[c]for c in phones]
                if not 1<=len(ids)<=508:
                    raise TextBoundaryError('Zero/Nara phoneme context exceeded or empty')
                planned.append((part,phones,ids))
        # Validate the entire received request BEFORE any model can emit PCM.
        return planned


class ZeroNaraEngine:
    sample_rate=24000

    def __init__(self,config_path,espeak_data_parent=None):
        self.frontend=None;self.english=None;self.sessions=[]
        path=Path(config_path).resolve();root=path.parent
        config=json.loads(path.read_text('utf8'))
        if(config.get('pipeline')!='zero_nara_onnx'or config.get('model_revision')!=REVISION
           or config.get('language')not in('my','my_MM')or config.get('sample_rate')!=24000
           or config.get('speakers')!={'0':'Htet Myat'}):
            raise ValueError('Zero/Nara profile mismatch')
        verify(root)
        meta=json.loads((root/'metadata.json').read_text('utf8'))
        self.vocab=meta['vocab'];self.styles=np.asarray(meta['styles'],np.float32)
        self.centers=np.asarray(meta['centers'],np.int64)
        if(meta.get('voice')!='htet-myat'or meta.get('sample_rate')!=24000
           or meta.get('graph_variant')!='int8-decoder-v1'or meta.get('export_revision')!=2
           or self.vocab.get('$')!=0 or set(self.vocab.values())!=set(range(178))
           or self.styles.shape!=(8,256)or self.centers.shape!=(8,)
           or not np.isfinite(self.styles).all()or not np.all(np.diff(self.centers)>0)):
            raise ValueError('Zero/Nara metadata contract mismatch')
        try:
            for name,inputs,outputs in(
                ('encoder.onnx',{'tokens':'tensor(int64)','style':'tensor(float)'},{'durations','prosody','text'}),
                ('decoder.onnx',{'prosody':'tensor(float)','text':'tensor(float)','style':'tensor(float)'},None)):
                session=ort.InferenceSession(str(root/name),_session_options(),providers=['CPUExecutionProvider'])
                self.sessions.append(session)
                if {v.name:v.type for v in session.get_inputs()}!=inputs or(outputs is not None and {v.name for v in session.get_outputs()}!=outputs):
                    raise ValueError('Zero/Nara graph interface mismatch')
            parent=Path(espeak_data_parent)if espeak_data_parent else None
            self.english=IPAFrontend(parent/'espeak.dll'if parent else None,parent,'en-us',kokoro=True)
            self.frontend=ZeroFrontend(self.vocab,self.english)
        except BaseException:
            self.close();raise

    def _run(self,session,names,feeds,cancelled):
        if cancelled():return None
        options=ort.RunOptions();finished=threading.Event()
        def watch():
            while not finished.wait(.01):
                if cancelled():options.terminate=True;return
        watcher=threading.Thread(target=watch,daemon=True,name='ZeroNaraCancel');watcher.start()
        try:
            try:values=session.run(names,feeds,options)
            except Exception:
                if cancelled():return None
                raise
            if cancelled():return None
            if not all(np.isfinite(v).all()for v in values):raise ValueError('Nonfinite Zero/Nara output')
            return values
        finally:
            finished.set();watcher.join()

    def stream(self,text,cancel_check=None,speaker=None):
        if speaker not in(None,0):raise ValueError('Zero/Nara has one qualified speaker')
        cancelled=cancel_check or(lambda:False)
        if cancelled():return
        plan=self.frontend.plan(text)
        for _,phones,ids in plan:
            if cancelled():return
            index=int(np.argmin(abs(self.centers-len(ids))))
            style=self.styles[index][None]
            encoded=self._run(self.sessions[0],['durations','prosody','text'],
                {'tokens':np.asarray([[0,*ids,0]],np.int64),'style':style},cancelled)
            if encoded is None:return
            durations,prosody,encoded_text=encoded
            if(durations.shape!=(1,len(ids)+2)or durations.dtype.kind not in'iu'
               or np.any(durations<1)or int(durations.sum())>4096
               or prosody.ndim!=3 or encoded_text.ndim!=3
               or prosody.shape[0]!=1 or encoded_text.shape[0]!=1
               or prosody.shape[2]!=len(ids)+2 or encoded_text.shape[2]!=len(ids)+2
               or max(prosody.shape[1],encoded_text.shape[1])>1024):
                raise ValueError('Zero/Nara encoder duration/shape budget exceeded')
            if cancelled():return
            values=self._run(self.sessions[1],None,{'prosody':np.repeat(prosody,durations[0],axis=2),
                'text':np.repeat(encoded_text,durations[0],axis=2),'style':style},cancelled)
            if values is None:return
            if len(values)!=1:raise ValueError('Zero/Nara decoder output contract mismatch')
            audio=np.asarray(values[0],np.float32).reshape(-1)
            if not 1<=len(audio)<=24000*90:raise ValueError('Zero/Nara audio budget exceeded')
            if cancelled():return
            yield(np.clip(audio,-1,1)*32767).astype('<i2').tobytes()

    def close(self):
        if self.english is not None:self.english.close()
        self.frontend=self.english=None;self.sessions=[]
