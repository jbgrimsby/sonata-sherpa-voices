"""Explicit public Persian-v2 growing-KV export,not a C++ fallback.

Only reviewed ONNX/flat numeric assets;no publisher code,Torch or network at
runtime. Reuses the SAME Persian planning/G2P semantics as the private adapter.
"""
from dataclasses import dataclass
import hashlib,json,math,threading,time
from pathlib import Path
import numpy as np
import onnxruntime as ort
import sentencepiece
from sonata_persian_public import ASSETS,BUNDLE,ARCHITECTURE,REVISION,REFERENCE_SECONDS
from piper_hebrew_engine import _session_options
from persian_v2_frontend import PersianV2Frontend,beam_search
from persian_v2_engine import PersianV2Engine
from text_boundaries import TextBoundaryError

def _run(session,feeds,cancelled):
    if cancelled():return None
    options=ort.RunOptions();stop=threading.Event()
    def watch():
        while not stop.wait(.01):
            if cancelled():options.terminate=True;return
    thread=threading.Thread(target=watch,daemon=True,name='PersianPublicCancel');thread.start()
    try:
        try:result=session.run(None,feeds,options)
        except Exception:
            if cancelled():return None
            raise
        if cancelled():return None
        if not all(np.isfinite(v).all()for v in result):raise ValueError('Nonfinite public Persian output')
        return result
    finally:stop.set();thread.join()

class PublicFrontend(PersianV2Frontend):
    def __init__(self,root):
        self.sessions=[]
        try:
            for name in('g2p_encoder.onnx','g2p_decoder.onnx'):
                self.sessions.append(ort.InferenceSession(str(Path(root)/'onnx'/name),_session_options(),providers=['CPUExecutionProvider']))
        except BaseException:self.close();raise

    def _g2p_tokens(self,ids,mask,cancelled):
        # This public ByT5 transport appends EOS and exports last-token logits
        # at fixed batch1. Keep the SAME five-beam search,not the demo's greedy
        # substitution. Five serial batch1 calls are explicit,not fake batch5.
        ids=np.concatenate((ids,np.ones((1,1),np.int64)),axis=1);mask=np.ones_like(ids)
        hidden=self._run(self.sessions[0],{'input_ids':ids,'attention_mask':mask},cancelled)
        if hidden is None:return None
        if hidden.shape!=(1,ids.shape[1],512):raise ValueError('Public Persian G2P encoder shape mismatch')
        def step(beams):
            values=[]
            for row in beams:
                logits=self._run(self.sessions[1],{'decoder_input_ids':row[None,:],'hidden':hidden,'attention_mask':mask},cancelled)
                if logits is None:return None
                if logits.shape!=(1,384):raise ValueError('Public Persian G2P decoder shape mismatch')
                values.append(logits[0])
            return np.repeat(np.asarray(values)[:,None,:],beams.shape[1],axis=1)
        return beam_search(step,cancelled)

@dataclass(frozen=True)
class PreparedPublicPersian:
    state:tuple
    fingerprint:str

class PublicPersianPocket:
    conditioning_dim=1024
    reference_seconds=REFERENCE_SECONDS
    sample_rate=24000
    fixed_eos_threshold=-2.
    fixed_lsd_steps=1
    plan=PersianV2Engine.plan

    def _pieces(self,phones):
        # Public publisher text.js at deb016bd0cd9a41e8e327903d2712d6f3ecc81f0:
        # bindsToNext tests a TRAILING1;stripEzafe removes ALL1 only for acoustic
        # tokenization. Its learned G2P can emit an internal1 (Soruye1?ye).
        # Preserve every acoustic phone and trailing binding marker while
        # projecting that public metadata convention into the strict planner.
        # Raw text digits are still rejected before G2P;private v2 is unchanged.
        words=[word.replace('1','')+('1'if word.endswith('1')else'')for word in phones.split()]
        return PersianV2Engine._pieces(self,' '.join(words))

    def __init__(self,models_dir,language,tokenizer_path=None,precision='int8',temperature=.3,lsd_steps=4,eos_threshold=-2.):
        self.sessions={};self.frontend=None;self.last_stream_metrics=None;self._lock=threading.RLock()
        self.bundle_dir=Path(models_dir).resolve();self.temperature=temperature;self.lsd_steps=lsd_steps;self.eos_threshold=eos_threshold
        if language!=BUNDLE:raise ValueError('Public Persian checkpoint mismatch')
        self._fingerprint=BUNDLE+'|'+REVISION
        if tokenizer_path and Path(tokenizer_path).resolve()!=(self.bundle_dir/'tokenizer_ph.model').resolve():raise ValueError('Public Persian tokenizer identity mismatch')
        meta=json.loads((self.bundle_dir/'bundle.json').read_text('utf8'))
        if(meta.get('architecture')!=ARCHITECTURE or meta.get('bundle_name')!=BUNDLE or meta.get('public_revision')!=REVISION):
            raise ValueError('Public Persian bundle mismatch')
        try:
            for name,(size,digest)in ASSETS.items():
                path=(self.bundle_dir/name).resolve()
                if not path.is_relative_to(self.bundle_dir)or not path.is_file()or path.stat().st_size!=size:raise ValueError('Missing public Persian asset:'+name)
                with path.open('rb')as source:
                    if hashlib.file_digest(source,'sha256').hexdigest()!=digest:raise ValueError('Public Persian asset checksum mismatch:'+name)
            self.tokenizer=sentencepiece.SentencePieceProcessor(model_file=str(self.bundle_dir/'tokenizer_ph.model'))
            self.lut=np.fromfile(self.bundle_dir/'text_embeddings.f16.bin',dtype='<f2').reshape(4001,1024).astype('float32')
            self.projection=np.fromfile(self.bundle_dir/'latent_proj.f32.bin',dtype='<f4').reshape(1024,32)
            self.bos=np.fromfile(self.bundle_dir/'bos_emb.f32.bin',dtype='<f4').reshape(1,32)
            self.frontend=PublicFrontend(self.bundle_dir)
            for name in('flow_lm_step','voice_encoder','mimi_decoder'):
                self.sessions[name]=ort.InferenceSession(str(self.bundle_dir/'onnx'/(name+'.onnx')),_session_options(),providers=['CPUExecutionProvider'])
            expected={'inputs_embeds','noise'}|{axis+'_'+str(i)for i in range(6)for axis in('past_key','past_value')}
            if {v.name for v in self.sessions['flow_lm_step'].get_inputs()}!=expected:raise ValueError('Public Persian flow graph mismatch')
            self._parameters()
        except BaseException:self.close();raise

    def _parameters(self):
        if type(self.lsd_steps)is not int or not 1<=self.lsd_steps<=20:raise ValueError('Invalid requested public Persian LSD setting')
        # The public graph already fuses ONE flow step. Preserve a shared Big
        # preference such as4;do not claim to apply4,reset that file or fail a
        # compatible model only because another model uses a different knob.
        # This explicit fixed capability is disclosed in Details/actual metrics.
        if not math.isfinite(self.temperature)or not 0<=self.temperature<=2:raise ValueError('Invalid public Persian temperature')
        if not math.isfinite(self.eos_threshold)or not -10<=self.eos_threshold<=0:raise ValueError('Invalid requested public Persian EOS setting')

    @staticmethod
    def _bank(value):
        value=np.asarray(value)
        if(value.dtype!=np.float32 or value.ndim!=3 or value.shape[0]!=1 or not 2<=value.shape[1]<=63
           or value.shape[2]!=1024 or not np.isfinite(value).all()):raise ValueError('Invalid public Persian bank')
        return np.ascontiguousarray(value)

    def encode_voice(self,path):
        import soundfile as sf
        from pocket_mandarin_engine import resample_reference
        with sf.SoundFile(path)as source:
            rate=source.samplerate
            if not 8000<=rate<=96000 or source.channels not in(1,2)or not 0<source.frames<=round(REFERENCE_SECONDS*rate):
                raise ValueError('Public Persian reference exceeds whole-frame five-second limit')
            signal=source.read(dtype='float32',always_2d=True).mean(axis=1)
        if not np.isfinite(signal).all()or np.max(np.abs(signal))<1e-6:raise ValueError('Invalid/silent public Persian reference')
        if rate!=24000:signal=resample_reference(signal,rate)
        count=math.ceil(len(signal)/1920)*1920
        if count>62*1920:raise ValueError('Public Persian reference frame budget exceeded')
        signal=np.pad(signal,(0,count-len(signal))) # Only end-of-encoder lattice padding,NOT speech truncation.
        with self._lock:
            result=_run(self.sessions['voice_encoder'],{'audio':signal[None,None,:]},lambda:False)
        return self._bank(result[0])

    def _step(self,embeddings,state,noise,cancelled):
        length=embeddings.shape[1];past=state[0].shape[2]if state else 0
        if not 1<=length or past+length>256:raise TextBoundaryError('Public Persian state context exceeded')
        feeds={'inputs_embeds':np.ascontiguousarray(embeddings,np.float32),'noise':np.ascontiguousarray(noise,np.float32)}
        for i in range(6):
            for j,axis in enumerate(('past_key','past_value')):
                feeds[axis+'_'+str(i)]=state[2*i+j]if state else np.zeros((1,16,0,64),np.float32)
        result=_run(self.sessions['flow_lm_step'],feeds,cancelled)
        if result is None:return None
        if len(result)!=14 or result[0].shape!=(1,32)or result[1].shape!=(1,1):raise ValueError('Invalid public Persian flow outputs')
        if any(v.shape!=(1,16,past+length,64)for v in result[2:]):raise ValueError('Invalid public Persian growing state')
        return result[0],float(result[1][0,0]),tuple(result[2:])

    def prepare_audition(self,embedding,cache_root=None):
        value=self._bank(embedding)
        with self._lock:result=self._step(value,(),np.zeros((1,32),np.float32),lambda:False)
        state=result[2]
        for value in state:value.flags.writeable=False
        return PreparedPublicPersian(state,self._fingerprint)

    def prepare_voice_state(self,path):
        if isinstance(path,PreparedPublicPersian):
            if path.fingerprint!=self._fingerprint:raise ValueError('Public Persian state belongs to another model')
            return path
        from sonata_pocket_languages import metadata_path
        path=Path(path)
        if path.suffix.casefold()!='.npy'or path.stat().st_size>400000:raise ValueError('Invalid public Persian bank file')
        metadata=json.loads(metadata_path(path).read_text('utf8'))
        if metadata.get('target_bundle')!=BUNDLE:raise ValueError('Public Persian requires its own new bank')
        return self.prepare_audition(np.load(path,allow_pickle=False))

    def cache_path_for_voice(self,path):
        from pocket_variants import companion_directory
        return companion_directory(path)/('public-persian-'+REVISION+'.npz')

    def remove_voice_cache(self,path):return False # No persistent native cache is written by this adapter.

    def _generate(self,piece,voice,cancelled,rng):
        ids=self.tokenizer.encode(piece,out_type=int)
        if not ids or len(ids)>18 or any(i<0 or i>=4001 for i in ids):raise TextBoundaryError('Public Persian acoustic token budget')
        cap=math.ceil((len(ids)/3+2)*12.5)
        self.last_attempts=[]
        for attempt in range(3):
            if cancelled():return None
            result=self._step(self.lut[ids][None,:],voice.state,np.zeros((1,32),np.float32),cancelled)
            if result is None:return None
            state=result[2];x=self.bos@self.projection.T;latents=[];terminated=False
            for _ in range(cap):
                noise=rng.normal(0,math.sqrt(self.temperature),(1,32)).astype('float32')
                result=self._step(x[:,None,:],state,noise,cancelled)
                if result is None:return None
                latent,eos,state=result
                if eos>self.fixed_eos_threshold:terminated=True;break
                latents.append(latent);x=latent@self.projection.T
            self.last_attempts.append(dict(attempt=attempt+1,frames=len(latents),cap=cap,terminated=terminated))
            if not terminated or not latents:continue # Never release capped/empty attempt as completed speech.
            result=_run(self.sessions['mimi_decoder'],{'latent':np.stack(latents,axis=1)},cancelled)
            if result is None:return None
            audio=result[0]
            if audio.shape!=(1,1,len(latents)*1920):raise ValueError('Public Persian decoder frame mismatch')
            return audio.reshape(-1)
        raise TextBoundaryError('Public Persian generation did not complete after bounded retries')

    def stream(self,text,voice,target_buffer_sec=.25,cancel_check=None,playback_speed=1.,max_chunk_frames=4):
        cancelled=cancel_check or(lambda:False)
        if cancelled():return
        self._parameters();started=time.perf_counter();first=None;generated=0
        if not math.isfinite(playback_speed)or not .1<=playback_speed<=10:raise ValueError('Invalid public Persian playback-speed request')
        with self._lock:
            prepared=self.prepare_voice_state(voice);plan=self.plan(text,cancelled)
            if plan is None:return
            rng=np.random.default_rng()
            for number,(_,phones,pieces)in enumerate(plan):
                for piece in pieces:
                    audio=self._generate(piece,prepared,cancelled,rng)
                    if audio is None:return
                    for offset in range(0,len(audio),1920*max(1,min(4,max_chunk_frames))):
                        if cancelled():return
                        if first is None:first=(time.perf_counter()-started)*1000
                        frame=audio[offset:offset+1920*max(1,min(4,max_chunk_frames))];generated+=len(frame);yield frame
                if number+1<len(plan):yield np.zeros(6000,np.float32)
        self.last_stream_metrics=dict(first_audio_ms=first,generated_seconds=generated/24000,
            elapsed_ms=(time.perf_counter()-started)*1000,temperature=self.temperature,lsd_steps=1,eos_threshold=-2.,requested_lsd_steps=self.lsd_steps,
            abi='public-growing-kv',note='Bounded piece decoded before PCM;not token-stream first-audio parity with native C++')

    def close(self):
        if self.frontend is not None:self.frontend.close();self.frontend=None
        self.sessions={}
