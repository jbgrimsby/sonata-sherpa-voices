"""Offline Ukrainian stress only,not ordinary-number or symbol semantics.

Context ONNX contract: stressonnx9a57fbdb (Apache2.0),Mykhailenko's
ukrainian-accentor-transformer1af13819 (MIT). Per-word fill:Silero Team MIT,
same exact stressonnx export. Original authored stress/dictionary are primary.
No imports of publisher runners,auto-download,Torch,Stanza or global changes.
"""
import gzip,hashlib,re,threading
from pathlib import Path
import numpy as np
import onnxruntime as ort
import sentencepiece
from text_boundaries import TextBoundaryError
from piper_hebrew_engine import _session_options

MODEL_REVISION='cb1594ddf81928e678a3a7ee7a22415e6e3a218f'
ASSETS={
 'context/encoder.onnx':(17928630,'b31e50f616d2849c7ca81887f4cef18c816d8a8ff5a5181b60c8f820b69c9097'),
 'context/decoder.onnx':(26414847,'242d8c5b15a3894c5e2bc32a4a785b90c22052cc6bb5bfdaaf2fd3f06b0f0574'),
 'context/tokenizer.model':(314495,'67f5dae88e72d41ab65e33db327d419925870a8ee9c5e7e01a627f48f45295bf'),
 'context/vocab.txt':(44106,'4aab551cb7cd3b3c1d031d0ae14c485fbe0805cbe751ec508c0f6eba617f68f3'),
 'word/accentor.onnx':(74749,'1de8dc05665c457da1ad448f081447aa4ca15a13a96a10cdf4b2b7295bca4d1f'),
 'word/embedding.npy':(8364544,'95b4fab814cea91b4cb1d2bf7213ad1adddd102a8c6749642becf62e52155255'),
 'word/ngram_dict.txt.gz':(727379,'a8a8ad82b57e30f536c60c8bc9be45cf1d593118cce58f10fad6afcbc35ca6f3'),
 'word/exceptions.txt.gz':(352153,'8bfd4412a6c0588449f419cbfa334d32c2285e3652cff9ada3052b82491a8104')}
VOWELS=set('аеєиіїоуюяАЕЄИІЇОУЮЯ')
ALPHA=set('абвгґдеєжзиіїйклмнопрстуфхцчшщьюя')
PART=re.compile("[А-Яа-яІіЇїЄєҐґ][А-Яа-яІіЇїЄєҐґ\u0301\u0300]*(?:['’ʼ][А-Яа-яІіЇїЄєҐґ][А-Яа-яІіЇїЄєҐґ\u0301\u0300]*)*")

def source_context_position(text,start,word):
    """Two attested context contrasts,not an invented semantic classifier.

    NationalCommission Ukrainian-as-foreign-language2024,p29/p49,4.1.2:
    відімкнути замо́к / екскурсію до за́мку. Preserve every original word.
    https://mova.gov.ua/storage/app/sites/19/standarty/06.09.2024%20%D0%92%D0%98%D0%94%D0%90%D0%9D%D0%9D%D0%AF_%D0%A3%D0%9C%D0%86.pdf
    """
    prefix=text[:start].replace('\u0301','').replace('\u0300','').casefold()
    whitespace=r'[ \t\r\n\u00a0\u202f]+'
    if word.casefold()=='замок'and re.search(r'(?<!\w)відімкнути'+whitespace+r'$',prefix):return 3
    if word.casefold()=='замку'and re.search(r'(?<!\w)екскурсію'+whitespace+'до'+whitespace+r'$',prefix):return 1
    return None

def verify(root):
    root=Path(root).resolve()
    for name,(size,digest)in ASSETS.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root)or not path.is_file()or path.stat().st_size!=size:raise ValueError('Missing Ukrainian stress asset:'+name)
        with path.open('rb')as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=digest:raise ValueError('Changed Ukrainian stress asset:'+name)

class TrieDictionary:
    """Exact original12.6MB source trie;no generated/hosted SQLite needed."""
    def __init__(self,path):
        from _sonata_uk_marisa import marisa_trie
        self.trie=marisa_trie.BytesTrie();self.trie.mmap(str(path))
    def lookup(self,word):
        normalized=word.translate(str.maketrans('’ʼ',"''"));patterns=set()
        for key in dict.fromkeys((word,word.lower(),word.title(),word.capitalize(),normalized,normalized.lower(),normalized.title(),normalized.capitalize())):
            values=self.trie.get(key)
            if values is None:continue
            if len(values)!=1:raise ValueError('Invalid Ukrainian trie record multiplicity')
            raw=values[0]
            options=[raw]if b'\xff'not in raw else[c.partition(b'\xfe')[0]for c in raw.split(b'\xff')if c]
            for option in options:
                positions=tuple(option)
                if any(not 1<=p<=len(word)or word[p-1]not in VOWELS for p in positions):raise ValueError('Invalid Ukrainian source stress position')
                patterns.add(positions)
        return patterns
    def close(self):self.trie=None

class UkrainianStressor:
    def __init__(self,root):
        self.sessions=[];root=Path(root).resolve();verify(root)
        try:
            self.sp=sentencepiece.SentencePieceProcessor(model_file=str(root/'context/tokenizer.model'))
            self.vocab=(root/'context/vocab.txt').read_text('utf8').splitlines();self.rows={v:i for i,v in enumerate(self.vocab)}
            self.bos,self.eos,self.unk=(self.rows[v]for v in('<s>','</s>','<unk>'))
            if len(self.vocab)!=4096:raise ValueError('Invalid Ukrainian context vocabulary')
            self.weights=np.load(root/'word/embedding.npy',allow_pickle=False)
            if self.weights.shape!=(130694,16)or self.weights.dtype!=np.float32 or not np.isfinite(self.weights).all():raise ValueError('Invalid Ukrainian stress embeddings')
            def lines(path,limit):
                with gzip.open(path,'rt',encoding='utf8')as f:
                    data=f.read(limit+1)
                if len(data)>limit:raise ValueError('Oversized Ukrainian stress table')
                return data.splitlines()
            self.ngrams={a:int(b)for a,b in(line.rsplit('\t',1)for line in lines(root/'word/ngram_dict.txt.gz',10_000_000))}
            self.exceptions={w:(int(s),int(y))for w,s,y in(line.split('\t')for line in lines(root/'word/exceptions.txt.gz',8_000_000))}
            if len(self.ngrams)!=130694 or any(not 0<=v<130694 for v in self.ngrams.values()):raise ValueError('Invalid Ukrainian ngrams')
            self.sessions=[ort.InferenceSession(str(root/name),_session_options(),providers=['CPUExecutionProvider'])for name in('context/encoder.onnx','context/decoder.onnx','word/accentor.onnx')]
            expected=[{'src_ids':'tensor(int64)'},{'prefix_ids':'tensor(int64)','memory':'tensor(float)'},{'pooled':'tensor(float)'}]
            if any({i.name:i.type for i in s.get_inputs()}!=e for s,e in zip(self.sessions,expected)):raise ValueError('Ukrainian stress graph contract mismatch')
        except BaseException:self.close();raise
    def _run(self,index,feed,cancelled):
        if cancelled():return None
        options=ort.RunOptions();done=threading.Event()
        def watch():
            while not done.wait(.01):
                if cancelled():options.terminate=True;return
        watcher=threading.Thread(target=watch,daemon=True,name='UkrainianStressCancel');watcher.start()
        try:
            try:out=self.sessions[index].run(None,feed,options)
            except Exception:
                if cancelled():return None
                raise
            if cancelled():return None
            if len(out)!=1 or not np.isfinite(out[0]).all():raise ValueError('Invalid Ukrainian stress graph output')
            return out[0]
        finally:done.set();watcher.join()
    def _translate(self,pieces,cancelled):
        src=np.asarray([[self.rows.get(p,self.unk)for p in pieces]],np.int64)
        memory=self._run(0,{'src_ids':src},cancelled)
        if memory is None:return None
        if memory.shape!=(1,len(pieces),256):raise ValueError('Invalid Ukrainian context encoder shape')
        memory=np.repeat(memory,2,axis=0);alive=np.zeros((2,0),np.int64);scores=np.asarray([0,-np.inf],np.float32);finished=[]
        maximum=min(256,2*len(pieces)+20)
        for step in range(maximum):
            prefix=np.concatenate([np.full((2,1),self.bos,np.int64),alive],axis=1)
            logits=self._run(1,{'prefix_ids':prefix,'memory':memory},cancelled)
            if logits is None:return None
            if logits.shape!=(2,4096):raise ValueError('Invalid Ukrainian context logits shape')
            if step<1:logits[:,self.eos]=-np.inf
            if alive.shape[1]:
                for b in range(2):
                    old=logits[b,alive[b]];logits[b,alive[b]]=np.where(old<0,old*1.2,old/1.2)
            m=logits.max(-1,keepdims=True);prob=logits-m-np.log(np.exp(logits-m).sum(-1,keepdims=True))
            flat=(prob+scores[:,None]).reshape(-1);candidates=np.argsort(-flat,kind='stable')[:4]
            parents,tokens=candidates//4096,candidates%4096;values=flat[candidates];last=step+1==maximum;keep=[];spare=2
            for k in range(2):
                choice=k
                if tokens[k]==self.eos or last:
                    hypothesis=list(alive[parents[k]])
                    if tokens[k]!=self.eos:hypothesis.append(int(tokens[k]))
                    finished.append((float(values[k])/(step+1),hypothesis))
                    for j in range(spare,4):
                        if tokens[j]!=self.eos:choice=j;spare=j+1;break
                keep.append(choice)
            if len(finished)>=2 or last:return[self.vocab[i]for i in max(finished,key=lambda p:p[0])[1]]
            alive=np.stack([np.append(alive[parents[j]],tokens[j])for j in keep]);scores=values[keep].astype(np.float32)
    def _context_marks(self,text,cancelled):
        # SentencePiece collapses layout whitespace. Project only that known
        # internal normalization to original indices;never replace caller text
        # or align changed letters/punctuation from the neural output.
        indexed=[]
        for i,c in enumerate(text):
            if c in'\u0300\u0301':continue
            if c in' \t\r\n\u00a0\u202f':
                if not indexed or indexed[-1][1]==' ':continue
                c=' '
            indexed.append((i,c))
        if indexed and indexed[-1][1]==' ':indexed.pop()
        indices=[i for i,c in indexed];clean=''.join(c for i,c in indexed)
        pieces=self.sp.encode(clean,out_type=str);chunks=[];part=[]
        for piece in pieces:
            if len(part)>=29:
                # Never cut a lexical item just to meet a neural-token budget.
                split=next((i for i in range(len(part)-1,0,-1)if part[i].startswith('▁')),None)
                if split is None:raise TextBoundaryError('One Ukrainian word exceeds context budget')
                chunks.append(part[:split]);part=part[split:]
            part.append(piece)
            if piece in'. , ! ?'.split():chunks.append(part);part=[]
        if part:chunks.append(part)
        output=[]
        for chunk in chunks:
            translated=self._translate(chunk,cancelled)
            if translated is None:return None
            output.extend(translated)
        prediction=''.join(p for p in output if p not in('<s>','</s>','<blank>')).replace('▁',' ')
        if prediction.startswith(' '):prediction=prediction[1:]
        # No fuzzy text repair:if the seq2seq model changes ANY source text,
        # use no context marks,never its replacement words/punctuation.
        if prediction.replace('\u0301','')!=clean:return set()
        marks=set();position=0
        for char in prediction:
            if char=='\u0301':
                if position and clean[position-1]in VOWELS:marks.add(indices[position-1])
            else:position+=1
        return marks
    def _word_position(self,word,cancelled,allowed=None):
        if len(word)>128:raise TextBoundaryError('Ukrainian word stress budget exceeded')
        if allowed is not None:
            allowed=set(allowed)
            if not allowed or any(not 0<=p<len(word)or word[p]not in VOWELS for p in allowed):raise ValueError('Invalid allowed Ukrainian stress positions')
            if len(allowed)==1:return next(iter(allowed))
        kept=[i for i,c in enumerate(word.lower())if c in ALPHA];clean=''.join(word.lower()[i]for i in kept)
        if not clean:raise TextBoundaryError('No Ukrainian word for stress prediction')
        if clean in self.exceptions:
            pos=self.exceptions[clean][0]
            if 0<=pos<len(kept)and word[kept[pos]]in VOWELS and(allowed is None or kept[pos]in allowed):return kept[pos]
        bounded='<'+clean+'>';ids=[self.ngrams[bounded[j:j+i]]for i in range(1,len(clean)+3)for j in range(len(bounded)-i+1)if bounded[j:j+i]in self.ngrams]
        pooled=self.weights[ids or[self.ngrams['UNK']]].mean(axis=0,keepdims=True)
        logits=self._run(2,{'pooled':pooled},cancelled)
        if logits is None:return None
        if logits.shape!=(1,10):raise ValueError('Invalid Ukrainian stress logits shape')
        scores=np.exp(logits-logits.max());scores/=scores.sum();ordinal=int(scores[0].argmax())
        vowels=[i for i,c in enumerate(word)if c in VOWELS]
        if allowed is not None:
            candidates=[(float(scores[0,i]),position)for i,position in enumerate(vowels[:10])if position in allowed]
            if not candidates:raise TextBoundaryError('Ukrainian dictionary stress exceeds predictor budget')
            return max(candidates,key=lambda p:p[0])[1]
        if scores[0,ordinal]<=.5 or ordinal>=len(vowels):raise TextBoundaryError('Ukrainian stress prediction is unresolved')
        return vowels[ordinal]
    def enrich(self,text,needs,allowed,cancel_check=None):
        self.last_decisions=[] # Offsets/reasons only,no private sentence log.
        cancelled=cancel_check or(lambda:False);pending=[m for m in PART.finditer(text)if needs(m.group())]
        if not pending:return text
        marks=self._context_marks(text,cancelled)
        if marks is None:return None
        edits=[]
        for m in pending:
            if cancelled():return None
            positions={p-m.start()for p in marks if m.start()<=p<m.end()}
            choices=allowed(m.group())
            cue=source_context_position(text,m.start(),m.group())
            if cue is not None and cue+1 in choices:position=cue;origin='attested_context'
            elif len(positions)==1 and(not choices or next(iter(positions))+1 in choices):
                position=next(iter(positions));origin='context_model'
            elif choices:
                # Jim explicitly accepts an occasional wrong STRESS over losing
                # the whole sentence. Choose a model-ranked legal dictionary
                # reading,not a different word or purported semantic certainty.
                position=self._word_position(m.group(),cancelled,{p-1 for p in choices});origin='dictionary_prior'
            else:position=self._word_position(m.group(),cancelled);origin='unknown_word_model'
            if position is None:return None
            if not 0<=position<len(m.group())or m.group()[position]not in VOWELS:raise ValueError('Invalid Ukrainian predicted stress')
            if choices and position+1 not in choices:raise TextBoundaryError('Ukrainian predicted stress conflicts with source dictionary')
            self.last_decisions.append(dict(start=m.start(),length=len(m.group()),stress=position,source=origin))
            edits.append(m.start()+position+1)
        for position in sorted(edits,reverse=True):text=text[:position]+'\u0301'+text[position:]
        return text
    def close(self):self.sessions=[]
