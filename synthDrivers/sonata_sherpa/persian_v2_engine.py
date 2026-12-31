"""Explicit Farsi-v2 profile:ONNX G2P then EXISTING verbatim Pocket runtime.

Not the existing Persian/English pipeline;no bank/model generation interchange.
Shared speech semantics own numerical intent/native labels before this engine.
"""
import ctypes,hashlib,json,re,wave,math,tempfile
from pathlib import Path
import numpy as np
from persian_v2_frontend import PersianV2Frontend
from text_boundaries import TextBoundaryError

REVISION='134cad15209415c2973f713a5c4c400b95f9bb02'
PROMPT_SHA='d7feec30f23ccd08177b4621fcedbd2794d023e603d66d3378a461d2edf65814'
# Added only after the retained exporter passes numerical checks.
TTS_ASSETS={
 'bos_before_voice.npy':(4224,'710851cc35320a3d39c95a6f17580d23c5297df4a0b43d4dbf339365f9271ecd'),
 'bundle.json':(1060,'bb138167875a814c194d765747b38bb0fa5dd0b1b3c71b3d27502469a1dbd90a'),
 'flow_lm_main.onnx':(302364168,'c3164a99925b74ee15ec08237514204d1ddea9e1797ac5d923e6e793ae499196'),
 'flow_lm_main_int8.onnx':(75865936,'34cc2bc511e393c9f97abae23ab7f58b0a0e6b8bdc5cd101fd0732a3ef35bcfd'),
 'flow_lm_flow.onnx':(39081891,'a502f1a192f6baf67a63dc89115fa6e93277615f964312b4f051197adbdd8df8'),
 'flow_lm_flow_int8.onnx':(39081891,'a502f1a192f6baf67a63dc89115fa6e93277615f964312b4f051197adbdd8df8'),
 'mimi_decoder.onnx':(41414681,'55050eead2706bb07e2df4581d1769ad88d8fd188709e11f97e03245f0710c8e'),
 'mimi_decoder_int8.onnx':(41414681,'55050eead2706bb07e2df4581d1769ad88d8fd188709e11f97e03245f0710c8e'),
 'mimi_encoder.onnx':(39261982,'752943082a0b663ce1bf02ee6db0332ebe6c09c6d7ceedeb96f6b275b182b1b1'),
 'text_conditioner.onnx':(16388310,'df131b79ec1353fc43b014c2d0d25e1d74ad52697a160e417b8662a518832e07'),
 'tokenizer.model':(301825,'603a537ad7d369aa7077b6c0fd20aaad86658448e59c4d1b0050e4c01a22fbed')}

def _inside(root,name):
    path=(root/name).resolve()
    if not path.is_relative_to(root)or not path.is_file():raise ValueError('Missing/escaped Persian-v2 asset')
    return path
def _verify(path,digest,size=None):
    if size is not None and path.stat().st_size!=size:raise ValueError('Persian-v2 asset size mismatch')
    with path.open('rb')as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=digest:raise ValueError('Persian-v2 asset checksum mismatch')

class PersianV2Engine:
    sample_rate=24000
    def __init__(self,config_path,*,reference_wav=None,tune_reference=True):
        self.frontend=self.native=self.voice=None
        path=Path(config_path).resolve();root=path.parent;profile=json.loads(path.read_text('utf8'))
        if(profile.get('pipeline')!='pocket_fa_v2_onnx_g2p'or profile.get('model_revision')!=REVISION
           or profile.get('language')!='fa_IR'):raise ValueError('Persian-v2 profile mismatch')
        precision=profile.get('precision','int8')
        if precision not in('int8','fp32'):raise ValueError('Unqualified Persian-v2 precision')
        try:
            bundle=(root/'tts').resolve()
            if not bundle.is_relative_to(root)or not TTS_ASSETS:raise ValueError('Unqualified Persian-v2 bundle')
            for name,(size,digest)in TTS_ASSETS.items():_verify(_inside(bundle,name),digest,size)
            prompt=_inside(root,'prompt.wav');_verify(prompt,PROMPT_SHA,206286)
            with wave.open(str(prompt),'rb')as f:
                if(f.getframerate()!=24000 or f.getnchannels()!=1 or f.getsampwidth()!=2
                   or not 0<f.getnframes()/24000<=5):raise ValueError('Unqualified Persian-v2 prompt')
            import sentencepiece
            self.tokenizer=sentencepiece.SentencePieceProcessor(model_file=str(bundle/'tokenizer.model'))
            self.frontend=PersianV2Frontend(_inside(root,'g2p/encoder.onnx').parent)
            from pocket_cpp_engine import PocketTTSCpp
            _verify(Path(__file__).resolve().parent/'pocket_cpp/pocket_africa_tts.dll',
              'ce172770c5b9f0d2e68a410a0aac3806735d625ab535b10ccaf91466b409e3fb')
            self.native=PocketTTSCpp(bundle,'persian-v2-private',precision=precision,temperature=.3,lsd_steps=1,eos_threshold=-2)
            setter=self.native._dll.ptt_set_snapshot_compaction
            setter.argtypes=[ctypes.c_void_p,ctypes.c_int];setter.restype=ctypes.c_int
            if setter(self.native._handle,0):raise ValueError('Persian-v2 full native snapshot rejected')
            # This exact public <=5s prompt is encoded for v2 ONLY. No existing
            # English/Persian bank or automatic clone/tuning policy is touched.
            self._reference_cache=root/'.private-v2-cache'
            self.reference_tuning=None
            if reference_wav is None:
                self.voice=self.native.prepare_audition(self.native.encode_voice(prompt),self._reference_cache)
            else:self.set_reference(reference_wav,tune=tune_reference)
        except BaseException:self.close();raise

    def set_reference(self,source,*,tune=True,cancel_check=None):
        """Explicit v2-only reference seam;not yet a public Manager/cloner offer.

        Keep the old voice until the new bounded recording is fully encoded.
        No existing bank/recording is overwritten or silently converted from
        v1/English. The future public-export adapter must qualify this again.
        """
        import soundfile as sf
        source=Path(source).resolve();signature=source.stat()
        cancelled=cancel_check or(lambda:False)
        if cancelled():raise InterruptedError('Persian-v2 reference cancelled')
        with tempfile.TemporaryDirectory(prefix='persian-v2-reference-')as temporary:
            record=None;reference=source
            if tune:
                from sonata_pocket_clone_reference import prepare
                reference,record=prepare('persian-v2-private',source,temporary,cancelled,local_source=True)
            with sf.SoundFile(reference)as audio:
                if not 8000<=audio.samplerate<=96000 or audio.channels not in(1,2)or not 0<audio.frames<=5*audio.samplerate:
                    raise ValueError('Persian-v2 reference must be bounded to five seconds')
            embedding=self.native.encode_voice(reference)
            if cancelled():raise InterruptedError('Persian-v2 reference cancelled')
            after=source.stat()
            if (after.st_size,after.st_mtime_ns)!=(signature.st_size,signature.st_mtime_ns):raise ValueError('Persian-v2 reference changed during encoding')
            voice=self.native.prepare_audition(embedding,self._reference_cache)
            self.voice=voice;self.reference_tuning=record
            return embedding

    def _pieces(self,phones):
        # An ezafe-bound noun phrase is indivisible. The flag is removed ONLY
        # from acoustic text,after grouping,never interpreted as a digit.
        groups=[];current=[]
        for word in phones.split():
            if '1'in word and(not word.endswith('1')or word.count('1')!=1):raise TextBoundaryError('Misplaced Persian ezafe flag')
            current.append(word)
            if not word.endswith('1'):groups.append(' '.join(current));current=[]
        if current:raise TextBoundaryError('Incomplete Persian ezafe chain')
        result=[];piece=''
        def count(value):
            ids=self.tokenizer.encode(value.replace('1',''),out_type=int)
            if self.tokenizer.unk_id()in ids:raise TextBoundaryError('Unknown Persian acoustic phone')
            return len(ids)
        for group in groups:
            if count(group)>18:raise TextBoundaryError('Persian phrase exceeds qualified token budget')
            proposed=(piece+' '+group).strip()
            if piece and count(proposed)>18:result.append(piece.replace('1',''));piece=group
            else:piece=proposed
        if piece:result.append(piece.replace('1',''))
        return result

    def plan(self,text,cancel_check=None):
        cancelled=cancel_check or(lambda:False)
        if not isinstance(text,str)or len(text)>4096 or '\0'in text:raise TextBoundaryError('Invalid Persian-v2 text budget/type')
        result=[]
        for original in re.split(r'(?<=[.!؟?])\s+',text.strip()):
            if cancelled():return None
            if not original:continue
            phones=self.frontend.phonemize(original,cancelled)
            if phones is None:return None
            if not phones:raise TextBoundaryError('Persian-v2 input produced no phones')
            pieces=self._pieces(phones)
            if not pieces:raise TextBoundaryError('Persian-v2 input produced no acoustic tokens')
            result.append((original,phones,pieces))
        return result

    def _audio_frames(self,piece,cancelled):
        token_count=len(self.tokenizer.encode(piece,out_type=int))
        if token_count>4:
            yield from self.native.stream(piece,self.voice,cancel_check=cancelled,max_chunk_frames=4)
            return
        # The publisher explicitly recommends retrying generations which run
        # to their token-derived limit. A reproduced one-token 'bist' did this
        # with near-silent noise. Hold ONLY tiny utterances until termination;
        # do not emit the failed attempt and then append a second reading.
        # This is not a hiss/speech classifier:never trim/alter accepted PCM,
        # pad phonemes,change text/voice,or suppress unrelated native errors.
        budget=math.ceil((token_count/3.+2.)*12.5)*1920
        self.last_short_attempts=[]
        for attempt in range(3):
            if cancelled():return
            frames=[];samples=0
            for frame in self.native.stream(piece,self.voice,cancel_check=cancelled,max_chunk_frames=4):
                if cancelled():return
                value=np.asarray(frame,np.float32).reshape(-1)
                if not np.isfinite(value).all():raise ValueError('Nonfinite Persian-v2 PCM')
                samples+=len(value)
                if samples>budget+4*1920 or len(frames)>budget//1920+4:raise TextBoundaryError('Persian-v2 short generation exceeded native budget')
                frames.append(value)
            if cancelled():return
            if not samples:raise TextBoundaryError('Persian-v2 short generation produced no audio')
            capped=samples>=budget
            self.last_short_attempts.append(dict(attempt=attempt+1,samples=samples,budget=budget,capped=capped))
            if not capped:
                yield from frames
                return
        raise TextBoundaryError('Persian-v2 short generation did not terminate after bounded retries')

    def stream(self,text,cancel_check=None,speaker=None):
        if speaker not in(None,0,'0'):raise ValueError('Unknown Persian-v2 speaker')
        cancelled=cancel_check or(lambda:False)
        plan=self.plan(text,cancelled)
        if plan is None:return
        for sentence_index,(_,phones,pieces)in enumerate(plan):
            for piece in pieces:
                if cancelled():return
                samples=0
                # Complete input/G2P/token plan admitted before the first PCM.
                # Never skip a failed word or retry/change selected models.
                for frame in self._audio_frames(piece,cancelled):
                    if cancelled():return
                    audio=np.asarray(frame,dtype=np.float32).reshape(-1);samples+=len(audio)
                    if not np.isfinite(audio).all():raise ValueError('Nonfinite Persian-v2 PCM')
                    if samples>24000*12:raise TextBoundaryError('Persian-v2 exceeded bounded piece audio budget')
                    if audio.size:yield(np.clip(audio,-1,1)*32767).astype('<i2').tobytes()
            # Publisher's sentence separation only,not a global audio filter.
            if sentence_index+1<len(plan)and not cancelled():yield b'\0'*(24000//4*2)

    def close(self):
        if self.frontend is not None:self.frontend.close();self.frontend=None
        if self.native is not None:self.native.close();self.native=None
        self.voice=None
