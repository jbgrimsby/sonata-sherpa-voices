"""Exact Homo-GE2PE/ByT5 ONNX G2P;no Torch/network/model download at runtime.

MIT model/Elnaz Rahmati;Apache-2.0 ByT5 base. Decoder uses the publisher's five
beams/early stopping,not a different phoneme model or guessed transliteration.
Input numbers belong to shared upstream speech semantics,not this frontend.
"""
import hashlib
from pathlib import Path
import re
import threading
import unicodedata

import numpy as np
import onnxruntime as ort
from piper_hebrew_engine import _session_options
from text_boundaries import TextBoundaryError

REVISION='333a361068c01cf649877574d8b8b809a7834251'
ASSETS={'encoder.onnx':(13436003,'5d45e4bf77e658a4505b675d2cd4c25f02b88ad8e5f91c793bdce8c415cbe95a'),
 'decoder.onnx':(20547761,'4080cd5028f009fa5db5f81c6ae5aa5150d40ee64878bad95ceb4c96f9e1c25a')}
_TO_MODEL=str.maketrans({'/':'a','a':'A','@':'?','$':'S','c':'C'})


def _log_softmax(values):
    values=values.astype(np.float64);values-=np.max(values,axis=-1,keepdims=True)
    return values-np.log(np.exp(values).sum(axis=-1,keepdims=True))


def beam_search(step,cancelled=lambda:False,maximum=512):
    """Bounded conventional five-beam length-normalized,early-stop decoding."""
    if not 2<=maximum<=512:raise ValueError('Invalid Persian G2P token budget')
    beams=np.zeros((5,1),np.int64);scores=np.asarray([0,-1e9,-1e9,-1e9,-1e9],np.float64);finished=[]
    for _ in range(1,maximum):
        if cancelled():return None
        logits=step(beams)
        if logits is None:return None
        if logits.shape!=(5,beams.shape[1],384)or not np.isfinite(logits).all():raise ValueError('Invalid Persian G2P decoder logits')
        ranked=_log_softmax(logits[:,-1,:])+scores[:,None]
        order=np.argsort(ranked.reshape(-1),kind='stable')[::-1][:10]
        next_beams=[];next_scores=[]
        for rank,index in enumerate(order):
            parent,token=divmod(int(index),384);score=float(ranked[parent,token])
            if token==1:
                if rank<5:finished.append((score/beams.shape[1],np.append(beams[parent],1)))
            elif len(next_beams)<5:
                next_beams.append(np.append(beams[parent],token));next_scores.append(score)
        finished=sorted(finished,key=lambda p:p[0],reverse=True)[:5]
        if len(finished)==5:return finished[0][1].tolist()
        if len(next_beams)!=5:raise ValueError('Incomplete Persian G2P beam set')
        beams=np.asarray(next_beams,np.int64);scores=np.asarray(next_scores,np.float64)
    raise TextBoundaryError('Persian G2P did not terminate within its token budget')


class PersianV2Frontend:
    def __init__(self,root):
        self.sessions=[];root=Path(root).resolve()
        try:
            for name,(size,digest)in ASSETS.items():
                path=(root/name).resolve()
                if not path.is_relative_to(root)or not path.is_file()or path.stat().st_size!=size:raise ValueError('Missing Persian G2P graph')
                with path.open('rb')as f:
                    if hashlib.file_digest(f,'sha256').hexdigest()!=digest:raise ValueError('Persian G2P checksum mismatch')
                self.sessions.append(ort.InferenceSession(str(path),_session_options(),providers=['CPUExecutionProvider']))
            if {v.name:v.type for v in self.sessions[0].get_inputs()}!={'input_ids':'tensor(int64)','attention_mask':'tensor(int64)'}:
                raise ValueError('Persian G2P encoder contract mismatch')
            if {v.name:v.type for v in self.sessions[1].get_inputs()}!={'decoder_input_ids':'tensor(int64)','hidden':'tensor(float)','attention_mask':'tensor(int64)'}:
                raise ValueError('Persian G2P decoder contract mismatch')
        except BaseException:self.close();raise

    def _run(self,session,feeds,cancelled):
        if cancelled():return None
        options=ort.RunOptions();stop=threading.Event()
        def watch():
            while not stop.wait(.01):
                if cancelled():options.terminate=True;return
        thread=threading.Thread(target=watch,daemon=True,name='PersianG2PCancel');thread.start()
        try:
            try:result=session.run(None,feeds,options)
            except Exception:
                if cancelled():return None
                raise
            if cancelled():return None
            if len(result)!=1 or not np.isfinite(result[0]).all():raise ValueError('Invalid Persian G2P output')
            return result[0]
        finally:stop.set();thread.join()

    def phonemize(self,text,cancel_check=None):
        cancelled=cancel_check or(lambda:False)
        if cancelled():return None
        if not isinstance(text,str)or '\0'in text or len(text)>512:raise TextBoundaryError('Persian G2P text budget/type invalid')
        if any(c.isdecimal()for c in text):raise TextBoundaryError('Persian G2P requires upstream expanded number words')
        # Question punctuation is removed exactly as in the model's training
        # contract;explicit native symbol labels arrive as WORDS and stay words.
        text=text.replace('؟','').replace('?','').strip()
        if not text:return ''
        def allowed(c):
            return(c.isspace()or c in'،؛.!\u200c'or
              ('\u0600'<=c<='\u06ff'and unicodedata.category(c)[0]in'LM'))
        if not all(allowed(c)for c in text):raise TextBoundaryError('Persian G2P requires supported words,not raw symbols/foreign script')
        if not any(c.isalpha()for c in text):raise TextBoundaryError('Persian G2P has no supported word')
        raw=text.encode('utf8')
        if len(raw)>512:raise TextBoundaryError('Persian G2P byte context exceeded')
        ids=np.asarray([[b+3 for b in raw]],np.int64);mask=np.ones_like(ids)
        tokens=self._g2p_tokens(ids,mask,cancelled)
        if tokens is None:return None
        if any(t<3 or t>258 for t in tokens[1:-1]):raise TextBoundaryError('Unexpected Persian G2P special token')
        try:phones=bytes(t-3 for t in tokens[1:-1]).decode('utf8').strip()
        except (ValueError,UnicodeError)as e:raise TextBoundaryError('Invalid Persian G2P byte tokens')from e
        if not phones or not re.fullmatch(r'[A-Za-z /@$;?1]+',phones):raise TextBoundaryError('Unsupported Persian G2P notation')
        # Keep the internal ezafe flag until TTS chunk planning;it is NOT a digit.
        return phones.translate(_TO_MODEL)

    def _g2p_tokens(self,ids,mask,cancelled):
        # The original private export's exact batch/sequence behavior stays
        # here;public formats override only graph transport,not semantics.
        hidden=self._run(self.sessions[0],{'input_ids':ids,'attention_mask':mask},cancelled)
        if hidden is None:return None
        if hidden.shape!=(1,ids.shape[1],512):raise ValueError('Persian G2P encoder shape mismatch')
        hidden=np.repeat(hidden,5,axis=0);mask=np.repeat(mask,5,axis=0)
        return beam_search(lambda beams:self._run(self.sessions[1],{'decoder_input_ids':beams,'hidden':hidden,'attention_mask':mask},cancelled),cancelled)

    def close(self):self.sessions=[]
