"""Exact Sorani CPU engine;JSON newline map and verified sid0 only.

No generic Piper validation relaxation,number grammar,publisher imports,
speech trimming,rerolling or alternate speaker. Normalization and measured
sub-bass cleanup are model-local;sample count is retained without rescaling.
"""
import json
from pathlib import Path
import threading
import numpy as np
import onnxruntime as ort
from text_boundaries import TextBoundaryError,safe_cut
from vekol_profile import profile,verify
from vekol_text import IDS,phoneme_ids


def remove_rumble(samples,cancel_check=None):
    """Attenuate this graph's measured DC/sub-bass without deleting time.

    The sealed pre-player captures contain a drifting roughly25--55Hz rumble,
    including their non-speech edges. A zero-phase12th-order65Hz Butterworth
    amplitude response leaves100Hz and above essentially unchanged. Padding
    prevents circular wraparound;there is no rescaling,cropping,tail detection,
    per-chunk gain or sentence rerender. No scipy/runtime dependency is added.
    """
    cancelled=cancel_check or (lambda:False)
    if cancelled():return None
    values=np.asarray(samples,dtype=np.float32).reshape(-1)
    if len(values)>22050*120 or not np.isfinite(values).all():
        raise ValueError('Invalid/beyond-budget Vekol cleanup input')
    if not len(values):return values.copy()
    pad=5513  # at least250ms each side;not emitted as additional audio.
    size=1<<(len(values)+2*pad-1).bit_length()
    work=np.zeros(size,dtype=np.float32)
    # Continue endpoint values into the guard region instead of introducing
    # a step to zero at a nonzero model edge (which would create ringing).
    work[:pad]=values[0]
    work[pad:pad+len(values)]=values
    work[pad+len(values):pad*2+len(values)]=values[-1]
    spectrum=np.fft.rfft(work)
    if cancelled():return None
    frequency=np.fft.rfftfreq(size,1/22050)
    gain=np.zeros_like(frequency)
    positive=frequency>0
    gain[positive]=1/np.sqrt(1+(65/frequency[positive])**24)
    spectrum*=gain
    result=np.fft.irfft(spectrum,n=size)[pad:pad+len(values)].astype(np.float32)
    if cancelled():return None
    return result


class VekolEngine:
    sample_rate=22050

    def __init__(self,config_path):
        self.session=None
        path=Path(config_path).resolve();config=json.loads(path.read_text('utf8'));expected=profile()
        for key in ('catalog_id','engine','pipeline','model','model_revision','phoneme_type','model_config','model_config_sha256','language','speakers','default_speaker','sample_rate','components'):
            if config.get(key)!=expected[key]:raise ValueError('Vekol profile mismatch: '+key)
        root=path.parent;verify(root);raw=json.loads((root/'model.onnx.json').read_text('utf8'))
        if (raw.get('phoneme_type')!='text' or raw['audio']['sample_rate']!=22050 or
                raw.get('num_speakers')!=2 or raw['phoneme_id_map']!={k:[v] for k,v in IDS.items()}):
            raise ValueError('Vekol exact text/newline/speaker contract mismatch')
        inf=raw['inference']
        self.scales=np.array([inf['noise_scale'],inf['length_scale'],inf['noise_w']],np.float32)
        if not np.isfinite(self.scales).all() or list(self.scales)!=list(np.array([.667,1.,.8],np.float32)):
            raise ValueError('Vekol qualified inference scale mismatch')
        options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
        options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        self.session=ort.InferenceSession(str(root/'model.onnx'),options,providers=['CPUExecutionProvider'])
        if {i.name:i.type for i in self.session.get_inputs()}!={'input':'tensor(int64)',
                'input_lengths':'tensor(int64)','scales':'tensor(float)','sid':'tensor(int64)'}:
            self.close();raise ValueError('Vekol graph input schema mismatch')
        if len(self.session.get_outputs())!=1:
            self.close();raise ValueError('Vekol graph output schema mismatch')

    def plan(self,text):
        if not isinstance(text,str) or len(text)>16384:raise TextBoundaryError('Vekol request budget exceeded')
        rows=[];remaining=text
        # Keep all actual newlines and spaces;the general Piper .lstrip() and
        # sentence splitter are deliberately not used for this exact map.
        while remaining:
            cut=safe_cut(remaining,256) if len(remaining)>256 else len(remaining)
            if not 0<cut<=len(remaining):raise TextBoundaryError('Vekol safe word boundary unavailable')
            chunk,remaining=remaining[:cut],remaining[cut:]
            try:normalized,ids=phoneme_ids(chunk)
            except ValueError as e:raise TextBoundaryError(str(e)) from e
            if ids:rows.append(dict(text=chunk,normalized=normalized,ids=ids))
        return rows

    def stream(self,text,cancel_check=None,speaker=None):
        if speaker is not None and int(speaker)!=0:raise ValueError('Only verified Vekol speaker zero is available')
        cancelled=cancel_check or (lambda:False)
        if cancelled():return
        plans=self.plan(text);options=ort.RunOptions();finished=threading.Event()
        def watch():
            while not finished.wait(.005):
                if cancelled():options.terminate=True;return
        watcher=threading.Thread(target=watch,name='VekolCancel',daemon=True);watcher.start()
        try:
            for row in plans:
                if cancelled():return
                ids=row['ids'];feed=dict(input=np.array([ids],np.int64),input_lengths=np.array([len(ids)],np.int64),
                                         scales=self.scales,sid=np.array([0],np.int64))
                try:audio=self.session.run(None,feed,options)[0]
                except Exception:
                    if cancelled():return
                    raise
                if cancelled():return
                samples=np.asarray(audio,np.float32).reshape(-1)
                if not len(samples) or len(samples)>22050*120 or not np.isfinite(samples).all():
                    raise ValueError('Invalid/beyond-budget Vekol audio')
                samples=remove_rumble(samples,cancelled)
                if samples is None or cancelled():return
                # Preserve complete utterance/sample count. The player's
                # existing user-controlled leading-silence policy stays owned
                # by that player;no model-specific guessed speech edge.
                pcm=(np.clip(samples,-1,1)*32767).astype('<i2')
                for start in range(0,len(pcm),2048):
                    if cancelled():return
                    yield pcm[start:start+2048].tobytes()
        finally:finished.set();watcher.join()

    def close(self):self.session=None
