"""KittenTTS2 Tiny in the existing helper, without Torch or Python spaCy.

Apache-2.0 inference/framing/folds adapted from KittenML/KittenTTS at
e344006520a67c09c97998f95b8eee262cdf2cb1. See bundled notices. Shared driver
processing owns number/letter expansion, playback rate, indexes and lookahead.
"""
import hashlib
import atexit
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import threading
import tempfile
import weakref

import numpy as np
import onnxruntime as ort

from sonata_kitten2 import assets, entry, store_id
from paradis_engine import FrenchFrontend, MAPPING, PUNCTUATION
from piper_hebrew_engine import text_chunks
from text_boundaries import TextBoundaryError, safe_cut

FOLD={'\u032a':'','\u0329':'','\u030d':'','\u032f':'','ɭ':'l','ɫ':'l','ɵ':'ø','ε':'ɛ',
      '^E':'','^F':'','^G':'','^H':'','{':'','}':'','[':'',']':'','¿':'','¡':'','\u202f':' '}
EXTRA={'\u2009':' ','\t':' ','«':'','»':'','‘':'','’':'',"'":'','~':'','·':'','#':'','g':'ɡ'}
ESPEAK={'de':'de','es':'es','it':'it','pt':'pt-br','ru':'ru','hi':'hi','fr':'roa/fr',
        'da':'da','fi':'fi','ko':'ko','nl':'nl','sv':'sv','sw':'sw','tr':'tr'}
_LOCK=threading.RLock()
_SESSIONS=weakref.WeakValueDictionary()
_ENGLISH=weakref.WeakValueDictionary()
_JAPANESE_ALIASES={}


def _clear_japanese_aliases():
    # Remove only our junction and its empty parent, NEVER the target tree.
    for folder,link,users in list(_JAPANESE_ALIASES.values()):
        try:
            if link.is_junction():os.rmdir(link)
            elif link.exists():continue
            os.rmdir(folder)
        except OSError:pass
    _JAPANESE_ALIASES.clear()


atexit.register(_clear_japanese_aliases)


def _japanese_runtime(directory):
    runtime=directory/'runtime'
    if os.name!='nt' or len(str(runtime))<180:return str(runtime),None
    # MeCab's own fixed-size argument buffer cannot use an extended NT path.
    # A helper-owned junction provides a genuinely short spelling of the SAME
    # verified files, with no copies, shell commands, privileges or OS changes.
    key=str(directory)
    with _LOCK:
        if key not in _JAPANESE_ALIASES:
            import _winapi
            folder=Path(tempfile.mkdtemp(prefix='Sonata-K2-'))
            link=folder/'j'
            try:_winapi.CreateJunction(str(directory),str(link))
            except BaseException:
                os.rmdir(folder);raise
            _JAPANESE_ALIASES[key]=[folder,link,0]
        _JAPANESE_ALIASES[key][2]+=1
        return str(_JAPANESE_ALIASES[key][1]/'runtime'),key


def _release_japanese_alias(key):
    if key is None:return
    with _LOCK:
        record=_JAPANESE_ALIASES.get(key)
        if record is None:return
        record[2]-=1
        if record[2]:return
        folder,link,_=record
        runtime=str(link/'runtime')
        if runtime in sys.path:sys.path.remove(runtime)
        if link.is_junction():os.rmdir(link)
        elif link.exists():raise RuntimeError('Japanese alias was replaced; refusing cleanup')
        os.rmdir(folder)
        del _JAPANESE_ALIASES[key]


class _JapaneseFrontend:
    def __init__(self,word_data,runtime,key):
        self.key=key;self.frontend=None
        from _sonata_kitten2_ja.cutlet import Cutlet
        self.frontend=Cutlet(word_data,Path(runtime)/'unidic_lite/dicdir')

    def __call__(self,text):return self.frontend(text)

    def close(self):
        self.frontend=None
        key,self.key=self.key,None
        _release_japanese_alias(key)


def fold(phonemes,version):
    for old,new in FOLD.items():phonemes=phonemes.replace(old,new)
    if version=='v2':
        for old,new in EXTRA.items():phonemes=phonemes.replace(old,new)
    return phonemes


class _Session:
    def __init__(self,path):
        options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
        options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        self.session=ort.InferenceSession(str(path),sess_options=options,providers=['CPUExecutionProvider'])
        if ({v.name:v.type for v in self.session.get_inputs()}!=
                {'input_ids':'tensor(int64)','style':'tensor(float)','speed':'tensor(float)'}
                or len(self.session.get_outputs())!=2):
            raise ValueError('Unsupported Kitten2 graph contract')


class _English:
    def __init__(self,lexicon):
        from sanotts.nano_g2p import NanoG2P, _NeuralFallback
        self.cmu=json.loads(Path(lexicon).read_text('utf-8'))
        neural=_NeuralFallback()
        def fallback(token):
            word=token.text.lower()
            phonemes=self.cmu.get(word)
            if not phonemes and word.endswith("'s") and word[:-2] in self.cmu:
                stem=self.cmu[word[:-2]]
                phonemes=stem+('s' if stem[-1] in 'ptkfθ' else 'ᵻz' if stem[-1] in 'szʃʒʧʤ' else 'z')
            return (phonemes,2) if phonemes else neural(token)
        self.g2p=NanoG2P(fallback=fallback)

    def __call__(self,text):
        from sanotts.nano_g2p import phonemize_to_string
        return phonemize_to_string(text,g2p=self.g2p)


class KittenEspeakFrontend(FrenchFrontend):
    def __init__(self,parent,language):
        super().__init__(parent);self.language=language

    def __call__(self,text):
        text=text.replace('«','“').replace('»','”').replace('(','«').replace(')','»')
        with self.phonemizer.operation(self.language) as dll:
            result=[];position=0
            for match in PUNCTUATION.finditer(text):
                result.extend((self._ipa(text[position:match.start()],dll),match.group()));position=match.end()
            result.append(self._ipa(text[position:],dll))
        phones=''.join(result).strip()
        for old,new in MAPPING:phones=phones.replace(old,new)
        return phones.replace('^','').replace('-','').replace('«','(').replace('»',')')


def _verified(path,spec):
    if not path.is_file() or path.stat().st_size!=spec['size']:raise ValueError('Kitten2 asset size mismatch: '+path.name)
    with path.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=spec['sha256']:raise ValueError('Kitten2 asset checksum mismatch: '+path.name)
    return path


def _japanese(root,config):
    directory=(root/config['frontend_dir']).resolve()
    marker=directory/'frontend-files.json'
    if hashlib.sha256(marker.read_bytes()).hexdigest()!=config.get('frontend_manifest_sha256'):
        raise ValueError('Kitten2 Japanese frontend manifest mismatch')
    manifest=json.loads(marker.read_text('utf-8'))
    if manifest.get('language')!='kitten_japanese' or not manifest.get('files'):raise ValueError('Wrong Japanese frontend')
    for name,digest in manifest['files'].items():
        path=PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or ':' in name or '\\' in name:raise ValueError('Unsafe Japanese frontend path')
        with (directory/name).open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:raise ValueError('Japanese frontend checksum mismatch')
    runtime,key=_japanese_runtime(directory)
    if runtime not in sys.path:sys.path.insert(0,runtime)
    try:return _JapaneseFrontend(directory/'runtime/kitten2-ja-words.txt',runtime,key)
    except BaseException:_release_japanese_alias(key);raise


class Kitten2Engine:
    sample_rate=24000

    def __init__(self,config_path,espeak_data_parent=None):
        self.holder=self.frontend=None;self._english=None;self.packs={}
        path=Path(config_path).resolve();config=json.loads(path.read_text('utf-8'))
        family,language,bundle=entry(config.get('catalog_id'))
        if (config.get('pipeline')!='kitten2_onnx' or config.get('sample_rate')!=24000
                or config.get('kitten2_family')!=family or config.get('kitten2_language')!=language
                or config.get('shared_model_id')!=store_id(config['catalog_id'])):
            raise ValueError('Invalid Kitten2 voice profile')
        self.language=language;self.version=bundle['phonemizer']
        model_root=(path.parent.parent/'_models'/store_id(config['catalog_id'])).resolve()
        if (path.parent/config['shared_model_path']).resolve()!=model_root:raise ValueError('Kitten2 shared-store mismatch')
        for name,spec in assets(config['catalog_id']).items():_verified(model_root/name,spec)
        declaration=bundle['languages'][language]
        for key,name in (('model',declaration['model_file']),('voices',declaration['voices']),('vocab','vocab.json')):
            if (path.parent/config[key]).resolve()!=model_root/name:raise ValueError('Kitten2 asset path mismatch')
        self.vocab={str(k):int(v) for k,v in json.loads((model_root/'vocab.json').read_text('utf-8')).items()}
        # Reserved framing0/10need not have glyph entries in the publisher's
        # byte-verified character dictionary. Do not infer them from Kokoro.
        if not self.vocab or any(not 0<=v<1024 for v in self.vocab.values()):raise ValueError('Unsupported Kitten2 vocabulary')
        voices=bundle['voices'][language]
        self.speaker_keys={i:v['key'] for i,v in enumerate(voices)}
        if config.get('speaker_keys')!={str(k):v for k,v in self.speaker_keys.items()}:raise ValueError('Kitten2 speaker mapping mismatch')
        with np.load(model_root/declaration['voices'],allow_pickle=False) as pack:
            if set(pack.files)!=set(self.speaker_keys.values()):raise ValueError('Kitten2 voice-pack inventory mismatch')
            for key in pack.files:
                array=np.asarray(pack[key],dtype=np.float32)
                if array.shape!=(510,256) or not np.isfinite(array).all():raise ValueError('Invalid Kitten2 speaker pack')
                self.packs[key]=array
        try:
            with _LOCK:
                model=str(model_root/declaration['model_file'])
                holder=_SESSIONS.get(model)
                if holder is None:holder=_Session(model);_SESSIONS[model]=holder
                self.holder=holder
                if language=='en':
                    lexical=model_root/'g2p/cmu_misaki_us.json'
                    if (path.parent/config['cmu_lexicon']).resolve()!=lexical:raise ValueError('Wrong Kitten2 name dictionary')
                    key=bundle['files']['g2p/cmu_misaki_us.json']['sha256']
                    self._english=_ENGLISH.get(key)
                    if self._english is None:self._english=_English(lexical);_ENGLISH[key]=self._english
                    self.frontend=self._english
                elif language=='ja':self.frontend=_japanese(path.parent,config)
                else:
                    if not espeak_data_parent:raise ValueError('Kitten2 needs paired NVDA eSpeak data')
                    self.frontend=KittenEspeakFrontend(espeak_data_parent,ESPEAK[language])
        except BaseException:self.close();raise

    def phonemize(self,text):
        if self.version=='v2':
            if self.language=='hi':text=text.replace('।','.').replace('॥','.')
        with _LOCK:result=self.frontend(text)
        phones=result[0] if isinstance(result,tuple) else result
        phones=fold(phones,self.version)
        if self.language=='hi' and self.version=='v2':
            phones=phones.replace('r.h','ɽʰ');phones=re.sub(r'r\.(?=[^\s.,?!;:…])','ɽ',phones)
            if re.search('[ड़ढ़]|[डढ]़',text):phones=phones.replace('r.','ɽ')
        if self.language=='ja':phones=''.join(ch for ch in phones if ch not in '-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ')
        return phones

    def _plan(self,text,cancelled):
        if len(text)>16384:raise TextBoundaryError('Kitten2 input budget exceeded')
        plan=[]
        for clause in text_chunks(text):
            if cancelled():return []
            phones=self.phonemize(clause)
            while phones:
                end=safe_cut(phones,350) if len(phones)>350 else len(phones)
                part,phones=phones[:end],phones[end:].lstrip()
                ids=[self.vocab[ch] if ch in self.vocab else self.vocab.get(',') for ch in part if ch in self.vocab or ch in '()']
                ids=[i for i in ids if i is not None]
                if ids:plan.append([0,*ids,10,0])
                elif any(ch.isalnum() for ch in clause):raise TextBoundaryError('Kitten2 frontend produced no usable speech')
        return plan

    def stream(self,text,cancel_check=None,speaker=None):
        cancelled=cancel_check or (lambda:False)
        speaker=0 if speaker is None else int(speaker)
        if speaker not in self.speaker_keys:raise ValueError('Kitten2 speaker unavailable')
        plan=self._plan(str(text),cancelled)
        if not plan or cancelled():return
        options=ort.RunOptions();finished=threading.Event()
        def monitor():
            while not finished.wait(.01):
                if cancelled():options.terminate=True;return
        watcher=threading.Thread(target=monitor,daemon=True,name='Kitten2Cancel');watcher.start()
        try:
            for index,ids in enumerate(plan):
                if cancelled():return
                pack=self.packs[self.speaker_keys[speaker]]
                style=pack[min(len(ids)-1,pack.shape[0]-1)][None]
                wave,durations=self.holder.session.run(None,dict(input_ids=np.asarray([ids],dtype=np.int64),style=style,
                    speed=np.asarray([1.0],dtype=np.float32)),options)
                if cancelled():return
                audio=np.asarray(wave,dtype=np.float32).reshape(-1);dur=np.asarray(durations).reshape(-1)
                if (not audio.size or audio.size>24000*180 or not np.isfinite(audio).all()
                        or dur.size!=len(ids) or (dur<0).any()):raise ValueError('Invalid Kitten2 waveform/durations')
                audio=np.clip(audio,-1,1);spf=max(1,round(len(audio)/max(int(dur.sum()),1)))
                lead=0 if index==0 else max(0,int(dur[0])-1)*spf
                trail=max(0,int(dur[-1])-1)*spf
                if lead+trail+spf<len(audio):audio=audio[lead:len(audio)-trail] if trail else audio[lead:]
                audio=np.ascontiguousarray(audio)
                fade=min(120,len(audio)//8)
                if fade:
                    audio[:fade]*=np.linspace(0,1,fade,dtype=np.float32);audio[-fade:]*=np.linspace(1,0,fade,dtype=np.float32)
                if index:yield bytes(round(.15*self.sample_rate)*2)
                yield (audio*32767).astype('<i2').tobytes()
        except Exception:
            if not cancelled():raise
        finally:finished.set();watcher.join()

    def close(self):
        front,self.frontend=self.frontend,None
        if isinstance(front,(KittenEspeakFrontend,_JapaneseFrontend)):front.close()
        self._english=None;self.holder=None;self.packs={}
