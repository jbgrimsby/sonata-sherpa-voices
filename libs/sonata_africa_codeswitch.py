"""Africa-only English phrase IPA, adapting AfriSpeech's MIT frontend.

Copyright (c) 2026 AfriSpeech / Ghana NLP; Copyright (c) Kyutai.
Full code notice: sonata_licenses/africa-tts-MIT.txt. Dictionary provenance and
CC-BY source attribution: resources/africa_codeswitch/NOTICES.txt.
No runtime download, eSpeak dependency, model replacement or UI-thread setup.
"""
from array import array
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re
import threading
import time
import unicodedata

ASSETS=Path(__file__).resolve().parents[1]/'resources/africa_codeswitch'
MAX_TEXT=32768
MAX_WORDS=4096
_lock=threading.Lock()
_lexicon=None
_guards=None
_WORD=re.compile(r'\S+')


class CompactLexicon:
    """Sorted UTF8 TSV plus32-bit offsets,not633k Python key/value objects."""
    def __init__(self,data):
        self.data=data
        self.offsets=array('I')
        start=0;previous=b''
        while start<len(data):
            end=data.find(b'\n',start)
            if end<0:end=len(data)
            if not 0<end-start<=2048:raise ValueError('Invalid English lexicon row size')
            key,sep,value=data[start:end].partition(b'\t')
            if not sep or not key or not value or b'\t' in value or key<=previous:
                raise ValueError('English lexicon must have sorted unique keys and IPA')
            if key.decode('utf8')!=key.decode('utf8').lower():
                raise ValueError('English lexicon keys must be lowercase')
            value.decode('utf8')
            self.offsets.append(start);previous=key;start=end+1

    def get(self,key):
        if not isinstance(key,str) or len(key)>1024:return None
        needle=key.lower().encode('utf8')
        if len(needle)>1024:return None
        return self._lookup(needle)

    @lru_cache(maxsize=4096)
    def _lookup(self,needle):
        left,right=0,len(self.offsets)
        while left<right:
            middle=(left+right)//2;start=self.offsets[middle]
            split=self.data.find(b'\t',start)
            candidate=self.data[start:split]
            if candidate<needle:left=middle+1
            elif candidate>needle:right=middle
            else:
                end=self.data.find(b'\n',split)
                return self.data[split+1:len(self.data) if end<0 else end].decode('utf8')
        return None


def lexicon():
    global _lexicon,_guards
    if _lexicon is None:
        with _lock:
            if _lexicon is None:
                started=time.monotonic()
                meta=json.loads((ASSETS/'manifest.json').read_text('utf8'))
                path=ASSETS/'codeswitch_en.tsv.gz'
                if not 0<meta['compressed_bytes']<=8*1024**2 or not 0<meta['expanded_bytes']<=32*1024**2:
                    raise ValueError('English code-switch dictionary exceeds its bounded contract')
                if path.stat().st_size!=meta['compressed_bytes']:
                    raise ValueError('English code-switch dictionary size mismatch')
                with path.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
                if digest!=meta['sha256']:raise ValueError('English code-switch dictionary checksum mismatch')
                with gzip.open(path,'rb') as f:data=f.read(meta['expanded_bytes']+1)
                if len(data)!=meta['expanded_bytes'] or len(data)>32*1024**2:
                    raise ValueError('English code-switch dictionary expansion mismatch')
                result=CompactLexicon(data)
                if len(result.offsets)!=meta['rows']:raise ValueError('English code-switch dictionary row mismatch')
                result.load_seconds=time.monotonic()-started
                _guards={k:frozenset(v) for k,v in meta['native_guards'].items()}
                _lexicon=result
    return _lexicon


def prewarm():
    """Called during African model loading in the helper/audition worker."""
    return lexicon()


def _parts(token):
    # Combining marks belong to the word,not punctuation. Leave native spelling
    # intact for its G2P; do not mistake a decomposed native vowel for English.
    def word(c):return c.isalnum() or c=='_' or unicodedata.category(c).startswith('M')
    start=0;end=len(token)
    while start<end and not word(token[start]):start+=1
    while end>start and not word(token[end-1]):end-=1
    return token[:start],token[start:end],token[end:]


def _native_ipa(text,code):
    if code!='tir' or 'መሰ፟ለ' not in text:
        from africa_g2p import g2p
        return g2p(text,code,output='ipa')
    from africa_g2p import G2P
    engine=G2P(code,output='ipa')
    # Teferra,Current Trends in Tigrinya Punctuation (2021),printed p31:
    # this exact marked word contrasts with unmarked መሰለ. Only the medial
    # consonant is geminated;never duplicate the syllable or name a bare mark.
    # The retained AfriSpeech tokenizer supports repeated s without UNK.
    # Keep the upstream G2P/data intact;do not extrapolate other marked words.
    from africa_g2p.normalizer import normalize_text,tokenize
    return ''.join('mɐssɐlɐ' if token.is_word and token.text=='መሰ፟ለ'
                   else engine.convert_word(token.text) if token.is_word else token.text
                   for token in tokenize(normalize_text(text)))


def convert(text,code,*,lookup=None,native=None,guards=None):
    if len(text)>MAX_TEXT:raise ValueError('African code-switch chunk is too long')
    if native is None:
        native=lambda value:_native_ipa(value,code)
    if lookup is None:
        lookup=lexicon()
        guards=_guards.get(code,())
    guards=frozenset(guards or ())
    words=list(_WORD.finditer(text))
    if len(words)>MAX_WORDS:raise ValueError('African code-switch chunk has too many words')
    parts=[_parts(m[0]) for m in words]
    substitutions=[];i=0
    while i<len(words):
        matched=False
        for count in range(min(5,len(words)-i),0,-1):
            selected=parts[i:i+count]
            if any(not p[1] or p[1].lower() in guards for p in selected):continue
            if count>1:
                # Never swallow punctuation or cross structural/newline boundaries.
                if any(selected[j][2] or selected[j+1][0] for j in range(count-1)):continue
                if any(any(c not in ' \u00a0\u202f' for c in text[words[j].end():words[j+1].start()]) for j in range(i,i+count-1)):continue
            phrase=' '.join(p[1].lower() for p in selected)
            ipa=lookup.get(phrase)
            if ipa is not None:
                start=words[i].start()+len(selected[0][0])
                end=words[i+count-1].end()-len(selected[-1][2])
                substitutions.append((start,end,ipa));i+=count;matched=True;break
        if not matched:i+=1
    if not substitutions:return native(text)
    def native_span(value):
        if not value.strip():return value
        leading=len(value)-len(value.lstrip());trailing=len(value)-len(value.rstrip())
        end=len(value)-trailing if trailing else len(value)
        return value[:leading]+native(value[leading:end])+value[end:]
    output=[];position=0
    for start,end,ipa in substitutions:
        output.extend((native_span(text[position:start]),ipa));position=end
    output.append(native_span(text[position:]))
    return ''.join(output)
