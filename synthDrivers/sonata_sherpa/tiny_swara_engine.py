"""Exact TinySwara BF/BM pairing; publisher files and other engines unchanged."""
import builtins
import ctypes
import json
import os
from pathlib import Path
import re
import sys
import threading
import types
import uuid
import numpy as np
import onnxruntime as ort
from espeak_runtime import EspeakClient
from tiny_swara_profile import verify,profile,DECLARED,EFFECTIVE


def remove_rumble(samples,cancel_check=None):
    """TinySwara-only measured sub-bass cleanup,after original peak scaling.

    BF/BM saved pre-player audio has strong roughly12--50Hz non-speech edge
    noise. Preserve every sample and the existing loudness factor;never infer
    speech edges or rescale the filtered result. Other model engines/player
    behavior are deliberately not changed by this correction.
    """
    stopped=cancel_check or (lambda:False)
    if stopped():return None
    values=np.asarray(samples,dtype=np.float32).reshape(-1)
    if len(values)>3000*256 or not np.isfinite(values).all():
        raise ValueError('Invalid/beyond-budget TinySwara cleanup input')
    if not len(values):return values.copy()
    pad=6000  #250ms at the exact24000Hz graph rate;not added to output.
    size=1<<(len(values)+2*pad-1).bit_length()
    work=np.zeros(size,dtype=np.float32)
    work[:pad]=values[0];work[pad:pad+len(values)]=values
    work[pad+len(values):pad*2+len(values)]=values[-1]
    spectrum=np.fft.rfft(work)
    if stopped():return None
    frequency=np.fft.rfftfreq(size,1/24000)
    gain=np.zeros_like(frequency);positive=frequency>0
    gain[positive]=1/np.sqrt(1+(65/frequency[positive])**24)
    result=np.fft.irfft(spectrum*gain,n=size)[pad:pad+len(values)].astype(np.float32)
    if stopped():return None
    return result


class TinySwaraEngine:
    def __init__(self,config_path,espeak_data_parent=None):
        self.session=None;self.client=None;self.module_name=None
        self.lock=threading.RLock()
        root=Path(config_path).resolve().parent
        config=json.loads(Path(config_path).read_text('utf8'))
        expected=profile()
        for key in ('id','pipeline','model','model_revision','language','speakers','sample_rate','default_speaker'):
            if config.get(key)!=expected[key]:raise ValueError('Unknown TinySwara profile '+key)
        verify(root)
        original=json.loads((root/'config.json').read_text('utf8'))
        if original.get('frontend_fingerprint')!=DECLARED:
            raise ValueError('Unknown TinySwara published frontend identity')
        self.sample_rate=24000
        try:
            # The reviewed publisher module reads these at import. Give only
            # this module a private os.environ view;never change process env or
            # import its package initializer/a downloader. Source bytes intact.
            environment=dict(os.environ,TINY_VOCA_INVENTORY=str(root/'inventory.json'),
                TINY_VOCA_LEXICON=str(root/'lexicon.json'),TINY_VOCA_FRONTEND='espeak')
            private_os=types.SimpleNamespace(environ=environment)
            real_import=builtins.__import__
            def local_import(name,*args,**kwargs):
                return private_os if name=='os' else real_import(name,*args,**kwargs)
            self.module_name='_sonata_tiny_swara_'+uuid.uuid4().hex
            text=types.ModuleType(self.module_name);sys.modules[self.module_name]=text
            path=root/'tiny_voca/text.py';text.__file__=str(path)
            text.__dict__['__builtins__']={**vars(builtins),'__import__':local_import}
            exec(compile(path.read_bytes(),str(path),'exec'),text.__dict__)
            self.text=text
            if text.frontend_fingerprint()!=EFFECTIVE or text.SYMBOL_TO_ID!=original['vocab']:
                raise ValueError('TinySwara tested compatibility fingerprint/token mismatch')
            if original['model']['max_tokens']!=512 or original['model']['max_frames']!=3000:
                raise ValueError('Unknown TinySwara framing limits')
            parent=Path(espeak_data_parent) if espeak_data_parent else None
            if parent is None:raise ValueError('TinySwara needs paired Bengali eSpeak DLL/data')
            self.client=EspeakClient(parent/'espeak.dll',parent,voice='bn')
            text.espeak_words=self._words
            options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
            options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
            self.session=ort.InferenceSession(str(root/expected['model']),options,providers=['CPUExecutionProvider'])
            names=['tokens','stress','voice','speed','pitch_shift','pitch_range']
            if [x.name for x in self.session.get_inputs()]!=names or [x.name for x in self.session.get_outputs()]!=['audio','durations']:
                raise ValueError('TinySwara graph interface mismatch')
        except BaseException:
            self.close();raise

    def _words(self,piece,voice=None):
        with self.client.operation(voice=voice or 'bn') as library:
            storage=ctypes.create_string_buffer((piece.rstrip('\n')+'\n').encode('utf8')+b'\0')
            pointer=ctypes.c_void_p(ctypes.addressof(storage));parts=[]
            while pointer.value:
                raw=library.espeak_TextToPhonemes(ctypes.byref(pointer),1,2|(ord('_')<<8))
                if not raw:break
                parts.append(raw.decode('utf8'))
        return self.text.parse_espeak(' '.join(parts))

    def stream(self,text,cancel_check=None,speaker=None):
        stopped=cancel_check or (lambda:False)
        if stopped():return
        speaker=0 if speaker is None else int(speaker)
        if speaker not in (0,1):raise ValueError('Unknown TinySwara fixed speaker')
        # Publisher sentence-level streaming. Never truncate tokens or frames;
        # reject an oversized sentence rather than change its content silently.
        sentences=[s.strip() for s in re.split(r'(?<=[.!?।…])\s+',str(text)) if s.strip()]
        with self.lock:
            for sentence in sentences:
                if stopped():return
                if not re.search(r'[.!?।…][\"\x27’”)\]]*$',sentence):sentence+='.'
                try:phones=self.text.phonemize(sentence)
                except self.text.NothingToPronounce:continue
                if phones.unknown or len(phones.ids)>512:
                    raise ValueError('Unsupported TinySwara phones/token budget')
                scalar=lambda n:np.asarray([n],np.float32)
                values=dict(tokens=np.asarray([phones.ids],np.int64),stress=np.asarray([phones.stress],np.int64),
                    voice=np.asarray([speaker],np.int64),speed=scalar(1.),pitch_shift=scalar(0.),pitch_range=scalar(1.))
                if stopped():return
                audio,durations=self.session.run(['audio','durations'],values)
                if stopped():return
                samples=np.asarray(audio[0],np.float32).reshape(-1)
                frames=float(np.asarray(durations).sum())
                if not samples.size or not np.isfinite(samples).all() or not 0<frames<3000 or frames*256!=samples.size:
                    raise ValueError('Invalid/truncated TinySwara audio')
                peak=float(np.max(np.abs(samples)))
                if peak<=0:raise ValueError('Silent TinySwara audio')
                # Keep the exact publisher loudness factor,then remove the
                # measured model rumble without normalizing it back up.
                samples=remove_rumble(samples*(.9/peak),stopped)
                if samples is None or stopped():return
                pcm=(np.clip(samples*32767,-32768,32767)).astype('<i2').tobytes()
                if not stopped():yield pcm

    def close(self):
        self.session=None
        if self.client is not None:self.client.close();self.client=None
        if self.module_name:sys.modules.pop(self.module_name,None);self.module_name=None
