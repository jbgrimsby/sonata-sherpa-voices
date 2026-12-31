"""Separate Tiny/Ettin contract in the existing CPU helper;Nano unchanged.

QuickJS lifetime is inherited,not a second runtime. No source interpolation,
Torch,downloads,phoneme truncation or arbitrary authored directive path.
"""
import json
from pathlib import Path
import threading
import numpy as np
import onnxruntime as ort
from _kale import Frontend
from kale_engine import ids_for
from kale_tiny_profile import profile,verify,NATIVE_IDS,VARIANTS
from text_boundaries import TextBoundaryError


class TinyFrontend(Frontend):
    def _initialize(self):
        super()._initialize();self._context.set_time_limit(2.)
        self._context.eval('globalThis.sonataTinyInit=(j)=>kaleFrontEnd.initEttin(j);'
            'globalThis.sonataTinyWords=(t,a)=>kaleFrontEnd.ipaWords(t,a);'
            'globalThis.sonataTinyEttin=(t,p,s,w)=>kaleFrontEnd.ettin(t,p,s,w);')
        self._context.get('sonataTinyInit')((self.root/'ettin-tokenizer.json').read_text('utf8'))
        self._words=self._context.get('sonataTinyWords');self._ettin=self._context.get('sonataTinyEttin')
        self._context.set_time_limit(1.)

    def words(self,text,accent,vocab):
        def execute():
            raw=self._invoke(self._words,text,accent)
            if not isinstance(raw,str) or len(raw)>256*1024:raise TextBoundaryError('Tiny word-plan budget')
            return [ids_for(word,vocab,accent=='en-gb') for word in json.loads(raw)]
        with self._lock:
            if self._closed:raise RuntimeError('Tiny frontend closed')
            return self._executor.submit(execute).result()

    def extra(self,text,previous,ids,per_word):
        def execute():
            raw=self._ettin(text,previous,json.dumps(ids),json.dumps(per_word))
            if not isinstance(raw,str) or len(raw)>2*1024**2:raise TextBoundaryError('Tiny Ettin output budget')
            return json.loads(raw)
        with self._lock:
            if self._closed:raise RuntimeError('Tiny frontend closed')
            return self._executor.submit(execute).result()

    def _destroy(self):
        self._words=self._ettin=None;super()._destroy()


def joined_words(per_word,space):
    result=[]
    for index,word in enumerate(per_word):
        if index:result.append(space)
        result.extend(word)
    return result


def contextual_words(ids,per_word,count,space):
    if joined_words(per_word,space)==ids:return per_word
    # Publisher wordIndex's fallback becomes exact k->word[k] when its
    # actual phoneme-space word count equals the text word count. Preserve
    # whole-sentence reductions/stress;do not re-G2P words independently.
    actual=[[]]
    for token in ids:
        if token==space:actual.append([])
        else:actual[-1].append(token)
    if len(actual)!=count or any(not word for word in actual):
        raise TextBoundaryError('Tiny long sentence lacks exact word alignment')
    if joined_words(actual,space)!=ids:raise ValueError('Tiny contextual token reconstruction failed')
    return actual


def validate_extra(value,ids):
    if not isinstance(value,dict):raise ValueError('Invalid Tiny Ettin plan')
    w,s=value.get('W'),value.get('S')
    if type(w)is not int or type(s)is not int or w<1 or s<1:raise ValueError('Invalid Tiny Ettin dimensions')
    if w>256 or s>512:return False
    if (len(value.get('ids',[]))!=s or len(value.get('widx',[]))!=len(ids)
            or len(value.get('wavg',[]))!=w*s
            or any(type(i)is not int or i<0 for i in value['ids'])
            or any(type(i)is not int or not 0<=i<w for i in value['widx'])):
        raise ValueError('Invalid Tiny Ettin alignment')
    average=np.asarray(value['wavg'],np.float32)
    if not np.isfinite(average).all() or (average<0).any() or (average>1).any():
        raise ValueError('Invalid Tiny Ettin word averages')
    return True


class KaleTinyEngine:
    sample_rate=24000
    def __init__(self,config_path):
        self.frontend=self.session=None
        path=Path(config_path).resolve();config=json.loads(path.read_text('utf8'))
        expected=profile(config.get('kale_variant'))
        for key in ('catalog_id','engine','pipeline','model','model_revision','language',
                    'speakers','native_voice_ids','default_speaker','sample_rate','components'):
            if config.get(key)!=expected[key]:raise ValueError('Tiny selected profile mismatch: '+key)
        self.variant=config['kale_variant'];self.default_speaker=expected['default_speaker']
        root=self.root=path.parent;verify(root)
        self.allowed_speakers=frozenset(VARIANTS[self.variant][1])
        self.vocab=json.loads((root/'tokenizer.json').read_text('utf8'))['model']['vocab']
        voices=json.loads((root/'voices.json').read_text('utf8'))
        if ([row['id'] for row in voices['voices']]!=NATIVE_IDS or voices['phonemes']!='kokoro-native'
                or voices['ettin_tokenizer']!='ettin-tokenizer.json'):
            raise ValueError('Tiny voice/token identity mismatch')
        self.voices={};self.voice_inputs=voices['voice_inputs']
        if sum(int(np.prod(row['dims'])) for row in self.voice_inputs)!=20:
            raise ValueError('Tiny requires its own20-float voice contract')
        for index in range(len(NATIVE_IDS)):
            row=voices['voices'][index];vid=row['id']
            accent='en-gb' if index in VARIANTS['gb'][1] else 'en-us'
            if row['order']!=index or row['accent']!=accent:raise ValueError('Tiny speaker/accent mismatch')
            styles=np.fromfile(root/f'voices/{vid}.bin',dtype='<f4').reshape(510,256)
            values=np.fromfile(root/f'voices/{vid}.extra.bin',dtype='<f4')
            if values.size!=20 or not np.isfinite(styles).all() or not np.isfinite(values).all():
                raise ValueError('Invalid Tiny style data')
            offset=0;feeds={}
            for item in self.voice_inputs:
                count=int(np.prod(item['dims']));feeds[item['name']]=values[offset:offset+count].reshape(item['dims']);offset+=count
            self.voices[index]=(styles,feeds)
        options=ort.SessionOptions();options.intra_op_num_threads=1;options.inter_op_num_threads=1
        options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        try:
            self.session=ort.InferenceSession(str(root/config['model']),options,providers=['CPUExecutionProvider'])
            inputs={'input_ids':'tensor(int64)','style':'tensor(float)','speed':'tensor(float)',
                'ettin_ids':'tensor(int64)','ettin_mask':'tensor(int64)','wavg':'tensor(float)','widx':'tensor(int64)',
                **{row['name']:'tensor(float)' for row in self.voice_inputs}}
            if {item.name:item.type for item in self.session.get_inputs()}!=inputs:
                raise ValueError('Tiny ONNX input mismatch')
            if [item.name for item in self.session.get_outputs()]!=['waveform']:
                raise ValueError('Tiny ONNX output mismatch')
            self.frontend=TinyFrontend(root)
        except BaseException:self.close();raise

    def activate_profile(self,config_path,config=None):
        path=Path(config_path).resolve()
        if path.parent!=self.root:return False
        config=json.loads(path.read_text('utf8')) if config is None else config
        if config.get('pipeline')!='kale_tiny_onnx':return False
        expected=profile(config.get('kale_variant'))
        for key in ('catalog_id','engine','pipeline','model','model_revision','language',
                    'speakers','native_voice_ids','default_speaker','sample_rate','components'):
            if config.get(key)!=expected[key]:raise ValueError('Tiny reused profile mismatch: '+key)
        verify(self.root)
        # Caller owns stop/join+model_lock;no queued old request may see this.
        self.variant=config['kale_variant'];self.default_speaker=expected['default_speaker']
        self.allowed_speakers=frozenset(VARIANTS[self.variant][1])
        return True

    def plan(self,text,cancelled=lambda:False):
        if not isinstance(text,str) or len(text)>16384:raise TextBoundaryError('Tiny text budget')
        accent='en-gb' if self.variant=='gb' else 'en-us';plans=[];previous='';total_averages=0
        for row in self.frontend(text,accent,cancelled):
            if cancelled():return []
            ids=ids_for(row['ipa'],self.vocab,self.variant=='gb')
            if not ids:continue
            per=self.frontend.words(row['text'],accent,self.vocab);words=row['text'].split()
            if len(per)!=len(words):raise ValueError('Tiny text/word plan mismatch')
            if len(ids)<=500:
                extra=self.frontend.extra(row['text'],previous,ids,per)
                if validate_extra(extra,ids):
                    plans.append((row['text'],ids,extra));previous=row['text'];total_averages+=extra['W']*extra['S']
                    if total_averages>2*1024**2:raise TextBoundaryError('Tiny request alignment budget')
                    continue
            # Exact whole-sentence phoneme-space->text word binding only.
            # No guessed proportion,token truncation,re-G2P or lost words.
            space=self.vocab[' ']
            per=contextual_words(ids,per,len(words),space)
            offset=0;reconstructed=[]
            while offset<len(words):
                if cancelled():return []
                end=offset;count=0
                while end<len(words) and end-offset<256:
                    needed=len(per[end])+(1 if end>offset else 0)
                    if count+needed>500:break
                    count+=needed;end+=1
                if end==offset:raise TextBoundaryError('Tiny single phoneme word exceeds budget')
                while True:
                    part=' '.join(words[offset:end]);part_ids=joined_words(per[offset:end],space)
                    extra=self.frontend.extra(part,previous,part_ids,per[offset:end])
                    if validate_extra(extra,part_ids):break
                    if end-offset<=1:raise TextBoundaryError('Tiny previous-text/Ettin budget cannot fit')
                    end=offset+max(1,(end-offset)//2)
                if reconstructed:reconstructed.append(space)
                reconstructed.extend(part_ids)
                plans.append((part,part_ids,extra));previous=part;offset=end
                total_averages+=extra['W']*extra['S']
                if total_averages>2*1024**2:raise TextBoundaryError('Tiny request alignment budget')
            if reconstructed!=ids:raise ValueError('Tiny long-sentence token preservation failed')
        return plans

    def stream(self,text,cancel_check=None,speaker=None):
        cancelled=cancel_check or (lambda:False)
        if cancelled():return
        speaker=self.default_speaker if speaker is None else int(speaker)
        if speaker not in self.allowed_speakers:raise ValueError('Tiny speaker not offered for selected language')
        styles,voice=self.voices[speaker]
        for _,ids,extra in self.plan(text,cancelled):
            if cancelled():return
            indexes=extra['widx']
            feeds={'input_ids':np.array([[0,*ids,0]],np.int64),'style':styles[len(ids)-1][None],
                'speed':np.ones(1,np.float32),**voice,'ettin_ids':np.array([extra['ids']],np.int64),
                'ettin_mask':np.ones((1,extra['S']),np.int64),
                'wavg':np.asarray(extra['wavg'],np.float32).reshape(1,extra['W'],extra['S']),
                'widx':np.array([[indexes[0],*indexes,indexes[-1]]],np.int64)}
            options=ort.RunOptions();finished=threading.Event()
            def watch():
                while not finished.wait(.005):
                    if cancelled():options.terminate=True;return
            watcher=threading.Thread(target=watch,name='KaleTinyCancel',daemon=True);watcher.start()
            try:
                try:audio=self.session.run(None,feeds,options)[0]
                except Exception:
                    if cancelled():return
                    raise
            finally:finished.set();watcher.join()
            if cancelled():return
            if audio.ndim!=2 or audio.shape[0]!=1 or not 0<audio.shape[1]<=24000*120 or not np.isfinite(audio).all():
                raise ValueError('Invalid Tiny waveform')
            yield (np.clip(audio[0],-1,1)*32767).astype('<i2').tobytes()

    def close(self):
        self.session=None
        if self.frontend is not None:self.frontend.close();self.frontend=None
