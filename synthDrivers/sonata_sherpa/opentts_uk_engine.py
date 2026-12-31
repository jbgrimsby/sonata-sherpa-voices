"""Exact OpenTTS-UK Piper plus offline unanimous stress-dictionary adapter.

No eSpeak substitution,model/reader/NLP download or global normalizer.
Source/terms/local modifications: _opentts_uk/SONATA-NOTICE.txt.
"""
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import threading
import unicodedata
import numpy as np
import onnxruntime as ort
from _opentts_uk.ipa import ipa
from _piper_hebrew.phoneme_ids import phonemes_to_ids
from piper_hebrew_engine import _session_options,text_chunks
from text_boundaries import TextBoundaryError

REVISION='ead54687ce5b5e3590672b0eef3307495465cdda'
SPEAKERS={0:'kateryna',1:'lada',2:'mykyta',3:'oleksa',4:'tetiana'}
ASSETS={
 'model.onnx':(77062245,'856913d03187bacc59315bcc9d4c02a21316b465ea1611f76f76a3838c67cade'),
 'model.onnx.json':(5865,'08c929640662c9b0ccc416f4c9f23e042ced320f0a51da108c8caedfdcff7191'),
 'stress.sqlite3':(102719488,'b396c7a102d8876e69ec7c3593e19a2d5b52a3df70dfbe96b31b914a2d39fb1e'),
}
_WORD=re.compile("[А-Яа-яІіЇїЄєҐґ][А-Яа-яІіЇїЄєҐґ\u0301\u0300]*(?:['’ʼ-][А-Яа-яІіЇїЄєҐґ][А-Яа-яІіЇїЄєҐґ\u0301\u0300]*)*")
_VOWELS=set('аеєиіїоуюяАЕЄИІЇОУЮЯ')
_PUNCT=set(" .,!?;:'’ʼ—-()\"\n\r\t\u00a0\u202f")


def verify(root,use_trie=False):
    root=Path(root).resolve()
    assets=dict(ASSETS)
    if use_trie:
        del assets['stress.sqlite3']
        assets['stress.trie']=(12584944,'c84b7add428b9fc1698b3abdac5a13f53361114d687eaa9b5e6116f1ca4fbbec')
    for name,(size,digest)in assets.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root)or not path.is_file()or path.stat().st_size!=size:
            raise ValueError('Missing or invalid OpenTTS Ukrainian asset: '+name)
        with path.open('rb')as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=digest:raise ValueError('OpenTTS Ukrainian checksum mismatch: '+name)


class UkrainianFrontend:
    def __init__(self,dictionary,id_map,stressor=None):self.dictionary=dictionary;self.id_map=id_map;self.stressor=stressor

    def _patterns(self,part):
        if hasattr(self.dictionary,'lookup'):return self.dictionary.lookup(part),False
        patterns=set();ambiguous=False
        normalized=part.translate(str.maketrans('’ʼ',"''"))
        for key in dict.fromkeys((part,part.lower(),part.title(),part.capitalize(),normalized,normalized.lower(),normalized.title(),normalized.capitalize())):
            row=self.dictionary.execute('SELECT positions FROM stress WHERE word=?',(key,)).fetchone()
            if row:
                if not row[0]:ambiguous=True
                else:patterns.add(tuple(row[0]))
        return patterns,ambiguous

    def _word(self,word):
        pieces=[]
        for part in word.split('-'):
            if any(c in'\u0301\u0300'and(i==0 or part[i-1]not in _VOWELS)for i,c in enumerate(part)):
                raise TextBoundaryError('Ukrainian stress must follow its original vowel')
            if '\u0301'in part or '\u0300'in part or sum(c in _VOWELS for c in part)<=1:
                pieces.append(part);continue
            patterns,ambiguous=self._patterns(part)
            if ambiguous or len(patterns)!=1:raise TextBoundaryError('OpenTTS Ukrainian requires authored stress for an unknown or ambiguous word')
            positions=next(iter(patterns))
            if any(not 1<=p<=len(part)or part[p-1]not in _VOWELS for p in positions):raise ValueError('Invalid Ukrainian dictionary positions')
            for p in sorted(positions,reverse=True):part=part[:p]+'\u0301'+part[p:]
            pieces.append(part)
        return '-'.join(pieces)

    def phones(self,text,cancel_check=None):
        if not isinstance(text,str)or len(text)>8192 or '\0'in text:raise TextBoundaryError('OpenTTS Ukrainian input budget/type invalid')
        if any(c not in _PUNCT for c in _WORD.sub('',text)):
            raise TextBoundaryError('OpenTTS Ukrainian requires supported written words,not raw digits/foreign text')
        if self.stressor is not None:
            def needs(part):
                try:self._word(part);return False
                except TextBoundaryError:
                    if'\u0301'in part or'\u0300'in part:raise
                    return True
            enriched=self.stressor.enrich(text,needs,lambda part:{p for pattern in self._patterns(part)[0]for p in pattern},cancel_check)
            if enriched is None:return None
        else:enriched=text
        stressed=_WORD.sub(lambda m:self._word(m.group()),enriched)
        phones=ipa(stressed,check_accent=False)
        # Exact punctuation framing from the pinned publisher example,not an
        # ordinary-text or user symbol rewrite before the speech boundary.
        phones=re.sub(r'\s*—\s*(?=[.,!?;]|$)','',phones)
        phones=re.sub(r'^\s*—\s*','',phones)
        phones=re.sub(r'\s*—\s*','; ',phones)
        phones=unicodedata.normalize('NFD',re.sub(r'\s+',' ',phones).strip())
        if any(p not in self.id_map for p in phones):raise TextBoundaryError('Unsupported Ukrainian IPA output')
        return stressed,phones


class OpenTtsUkrainianEngine:
    sample_rate=22050

    def __init__(self,config_path):
        self.session=self.dictionary=self.frontend=self.stressor=None
        path=Path(config_path).resolve();root=path.parent
        config=json.loads(path.read_text('utf8'))
        if(config.get('pipeline')!='opentts_uk_onnx'or config.get('model_revision')!=REVISION
           or config.get('language')not in('uk','uk_UA')or config.get('speakers')!={str(k):v for k,v in SPEAKERS.items()}):
            raise ValueError('OpenTTS Ukrainian profile mismatch')
        use_trie=config.get('dictionary_format')=='marisa'
        if config.get('dictionary_format')not in(None,'marisa'):raise ValueError('Unsupported Ukrainian dictionary format')
        if use_trie and(config.get('stress_backend')!='onnx-context-dictionary-v1'or config.get('stress_model_revision')!='cb1594ddf81928e678a3a7ee7a22415e6e3a218f'):
            raise ValueError('Unqualified Ukrainian stress profile')
        verify(root,use_trie)
        meta=json.loads((root/'model.onnx.json').read_text('utf8'))
        if meta.get('phoneme_type')!='text'or meta.get('audio',{}).get('sample_rate')!=22050 or meta.get('speaker_id_map')!={v:k for k,v in SPEAKERS.items()}:
            raise ValueError('OpenTTS Ukrainian config mismatch')
        self.id_map=meta['phoneme_id_map'];self.scales=np.asarray([.667,1.,.8],np.float32)
        if any(self.id_map.get(p)!=[i]for p,i in(('_',0),('^',1),('$',2))):raise ValueError('Invalid Ukrainian framing')
        try:
            if use_trie:
                from _opentts_uk.stress import TrieDictionary,UkrainianStressor
                self.dictionary=TrieDictionary(root/'stress.trie');self.stressor=UkrainianStressor(root/'stress')
            else:self.dictionary=sqlite3.connect((root/'stress.sqlite3').as_uri()+'?mode=ro&immutable=1',uri=True,check_same_thread=False)
            self.frontend=UkrainianFrontend(self.dictionary,self.id_map,self.stressor)
            self.session=ort.InferenceSession(str(root/'model.onnx'),_session_options(),providers=['CPUExecutionProvider'])
            if {v.name:v.type for v in self.session.get_inputs()}!={'input':'tensor(int64)','input_lengths':'tensor(int64)','scales':'tensor(float)','sid':'tensor(int64)'}:
                raise ValueError('OpenTTS Ukrainian graph mismatch')
        except BaseException:self.close();raise

    def _run(self,feed,cancelled):
        if cancelled():return None
        options=ort.RunOptions();finished=threading.Event()
        def watch():
            while not finished.wait(.01):
                if cancelled():options.terminate=True;return
        watcher=threading.Thread(target=watch,daemon=True,name='OpenTtsUkCancel');watcher.start()
        try:
            try:values=self.session.run(None,feed,options)
            except Exception:
                if cancelled():return None
                raise
            if cancelled():return None
            if len(values)!=1 or not np.isfinite(values[0]).all():raise ValueError('Invalid Ukrainian waveform')
            return np.asarray(values[0],np.float32).reshape(-1)
        finally:finished.set();watcher.join()

    def stream(self,text,cancel_check=None,speaker=None):
        speaker=0 if speaker is None else speaker
        if speaker not in SPEAKERS:raise ValueError('Unknown Ukrainian speaker')
        cancelled=cancel_check or(lambda:False)
        if cancelled():return
        if not isinstance(text,str)or len(text)>8192 or '\0'in text:raise TextBoundaryError('Ukrainian request budget/type invalid')
        # Complete input admission before emitting the first chunk.
        plan=[]
        for part in text_chunks(text,cancel_check=cancelled):
            if not any(c.isalpha()for c in part):
                if part.strip():self.frontend.phones(part)
                continue
            prepared=self.frontend.phones(part,cancel_check=cancelled)
            if prepared is None:return
            _,phones=prepared
            ids=phonemes_to_ids(list(phones),self.id_map)
            if not 3<=len(ids)<=1200:raise TextBoundaryError('Ukrainian phoneme budget exceeded')
            plan.append(ids)
        for ids in plan:
            if cancelled():return
            audio=self._run({'input':np.asarray([ids],np.int64),'input_lengths':np.asarray([len(ids)],np.int64),
              'scales':self.scales,'sid':np.asarray([speaker],np.int64)},cancelled)
            if audio is None:return
            if not 1<=len(audio)<=22050*30:raise ValueError('Ukrainian waveform budget exceeded')
            yield(np.clip(audio,-1,1)*32767).astype('<i2').tobytes()

    def close(self):
        if self.dictionary is not None:self.dictionary.close()
        if self.stressor is not None:self.stressor.close()
        self.dictionary=self.frontend=self.session=self.stressor=None
