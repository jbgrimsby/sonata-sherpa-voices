"""Kale Nano's exact CPU ONNX/voice contract in the normal Sonata helper.

No Node, downloads, upstream Python execution, truncation, global frontend or
arbitrary phoneme directives. Model text normalization is the pinned publisher
frontend; Sonata's caller/dictionary/character preparation remains unchanged.
"""
import json
from pathlib import Path
import threading
import numpy as np
import onnxruntime as ort
from kale_profile import MODEL_ID, NATIVE_IDS, profile, verify
from text_boundaries import TextBoundaryError
from _kale import Frontend

_PAIRS={'eɪ':'A','aɪ':'I','aʊ':'W','ɔɪ':'Y','tʃ':'ʧ','dʒ':'ʤ'}
_VOW=set('aeiouɑɐɒæəɘɚɛɜɝɞɪɨʊʉʌɔøœɤɯʏyAIWOYᵊᵻ')
_END=set(' .,!?;:')

def ids_for(ipa,vocab,gb):
    # Byte-for-byte equivalent token convention to publisher Python kn_ipa.
    chars=[c for c in ipa if c in vocab]
    pairs={**_PAIRS,**({'əʊ':'Q'} if gb else {'oʊ':'O'})}
    output=[];i=0
    while i<len(chars):
        two=''.join(chars[i:i+2])
        if two in pairs:output.append(pairs[two]);i+=2;continue
        c=chars[i];i+=1
        if gb:output.append(c);continue
        if c=='ː':continue
        output.extend(['ə','ɹ'] if c=='ɚ' else ['ɜ','ɹ'] if c=='ɝ' else ['T'] if c=='ɾ' else [c])
    for k in range(1,len(output)-1):
        if (output[k]=='ə' and output[k+1] in 'lnm'
                and (k+2==len(output) or output[k+2] in _END)
                and output[k-1] not in _VOW and output[k-1] not in 'ˈˌ' and not output[k-1].isspace()):output[k]='ᵊ'
    return [vocab[c] for c in output if c in vocab]

class KaleEngine:
    sample_rate=24000
    def __init__(self,config_path):
        self.frontend=self.session=None
        path=Path(config_path).resolve();config=json.loads(path.read_text('utf-8'))
        expected=profile(config.get('kale_variant'))
        for key in ('catalog_id','engine','pipeline','model','model_revision','language','speakers','native_voice_ids','default_speaker','sample_rate','components'):
            if config.get(key)!=expected[key]:raise ValueError('Kale selected profile mismatch: '+key)
        self.variant=config['kale_variant'];self.speakers={int(k):v for k,v in expected['native_voice_ids'].items()}
        root=path.parent;verify(root)
        self.vocab=json.loads((root/'tokenizer.json').read_text('utf-8'))['model']['vocab']
        voices=json.loads((root/'voices.json').read_text('utf-8'))
        if [v['id'] for v in voices['voices']]!=NATIVE_IDS:raise ValueError('Kale voice identity mismatch')
        self.voice_inputs=voices['voice_inputs'];self.voices={}
        for vid in self.speakers.values():
            styles=np.fromfile(root/f'voices/{vid}.bin',dtype='<f4').reshape(510,256)
            values=np.fromfile(root/f'voices/{vid}.extra.bin',dtype='<f4')
            if values.size!=84 or not np.isfinite(styles).all() or not np.isfinite(values).all():raise ValueError('Invalid Kale conditioning data')
            offset=0;feeds={}
            for item in self.voice_inputs:
                count=int(np.prod(item['dims']));feeds[item['name']]=values[offset:offset+count].reshape(item['dims']);offset+=count
            if offset!=values.size:raise ValueError('Invalid Kale conditioning shape')
            self.voices[vid]=(styles,feeds)
        options=ort.SessionOptions();options.intra_op_num_threads=1;options.inter_op_num_threads=1
        options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        try:
            self.session=ort.InferenceSession(str(root/config['model']),options,providers=['CPUExecutionProvider'])
            expected_inputs={'input_ids':'tensor(int64)','style':'tensor(float)','speed':'tensor(float)',**{v['name']:'tensor(float)' for v in self.voice_inputs}}
            if {i.name:i.type for i in self.session.get_inputs()}!=expected_inputs:raise ValueError('Kale ONNX input contract mismatch')
            if [o.name for o in self.session.get_outputs()]!=['waveform']:raise ValueError('Kale ONNX output contract mismatch')
            self.frontend=Frontend(root)
        except BaseException:self.close();raise

    def plan(self,text,cancelled):
        if len(text)>16384:raise TextBoundaryError('Kale request budget exceeded')
        if cancelled():return []
        rows=self.frontend(text,'en-gb' if self.variant=='gb' else 'en-us',cancelled)
        plan=[];space=self.vocab[' '];total=0
        for row in rows:
            ids=ids_for(row['ipa'],self.vocab,self.variant=='gb')
            # Split only on the real phoneme-space token; never truncate a word.
            while len(ids)>500:
                try:cut=len(ids[:501])-1-ids[:501][::-1].index(space)
                except ValueError:raise TextBoundaryError('Kale phoneme word budget exceeded') from None
                if cut==0:raise TextBoundaryError('Kale phoneme word budget exceeded')
                plan.append(ids[:cut]);ids=ids[cut+1:]
            if ids:plan.append(ids)
            total+=len(row['ipa'])
            if total>32768:raise TextBoundaryError('Kale phoneme plan budget exceeded')
            if cancelled():return []
        return plan

    def stream(self,text,cancel_check=None,speaker=None):
        speaker=int(speaker) if speaker is not None else (2 if self.variant=='gb' else 0)
        if speaker not in self.speakers:raise ValueError('Speaker not offered for selected Kale language')
        cancelled=cancel_check or (lambda:False)
        styles,extra=self.voices[self.speakers[speaker]]
        for ids in self.plan(text,cancelled):
            if cancelled():return
            options=ort.RunOptions();finished=threading.Event()
            def watch():
                while not finished.wait(.005):
                    if cancelled():options.terminate=True;return
            watcher=threading.Thread(target=watch,name='KaleCancel',daemon=True);watcher.start()
            try:
                try:
                    audio=self.session.run(None,{'input_ids':np.array([[0,*ids,0]],np.int64),'style':styles[len(ids)-1][None],
                        'speed':np.ones(1,np.float32),**extra},options)[0]
                except Exception:
                    if cancelled():return
                    raise
            finally:finished.set();watcher.join()
            if cancelled():return
            if audio.ndim!=2 or audio.shape[0]!=1 or not 0<audio.shape[1]<=self.sample_rate*120 or not np.isfinite(audio).all():
                raise ValueError('Invalid Kale waveform')
            yield (np.clip(audio[0],-1,1)*32767).astype('<i2').tobytes()

    def close(self):
        self.session=None
        if self.frontend is not None:self.frontend.close();self.frontend=None
