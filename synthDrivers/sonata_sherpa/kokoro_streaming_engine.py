"""Sonata GPL3+ streaming adapter for the published split Kokoro contract.

No upstream server, automatic prosody changes or second number normalizer.
Ordinary playback uses an opening reserve; accelerated playback retains complete
bounded chunks. ORT cancellation belongs to this request, never a shared session.
"""
import ctypes
import json
import math
from pathlib import Path
import threading

import numpy as np
import onnxruntime as ort
from kokoro_misaki_engine import KokoroMisakiEngine
from kokoro_streaming_profile import SPEAKERS, verify
from piper_hebrew_engine import _session_options
from text_boundaries import safe_cut, TextBoundaryError


class KokoroStreamingEngine(KokoroMisakiEngine):
    sample_rate=24000
    first_frames=64
    chunk_frames=64
    context_frames=8
    opening_samples=12000  # 500ms actual trimmed PCM, not silence before onset.

    def __init__(self,config_path):
        self.front=self.generator=self._phonemizer=self._british=None
        path=Path(config_path).resolve()
        config=json.loads(path.read_text('utf8'))
        if config.get('pipeline')!='kokoro_streaming':raise ValueError('Explicit streaming Kokoro pipeline required')
        verify(path.parent)
        self.vocab=json.loads((path.parent/'config.json').read_text('utf8'))['vocab']
        self.speakers={i:s for i,s in enumerate(SPEAKERS)}
        self.voice=np.fromfile(path.parent/'voices.bin',dtype='<f4').reshape(54,510,1,256)
        if not np.isfinite(self.voice).all():raise ValueError('Invalid streaming Kokoro voices')
        try:
            self._phonemizer=ctypes.CDLL(str(Path(__file__).with_name('sonata-misaki.dll')))
            for name in ('SonataMisakiPhonemizeUtf8','SonataMisakiPhonemizeBritishUtf8'):
                function=getattr(self._phonemizer,name)
                function.argtypes=[ctypes.c_char_p];function.restype=ctypes.c_void_p
            self._phonemizer.SonataMisakiFree.argtypes=[ctypes.c_void_p]
            self._phonemizer.SonataMisakiFree.restype=None
            self._british=self._phonemizer.SonataMisakiPhonemizeBritishUtf8
            options=_session_options()
            options.add_session_config_entry('session.intra_op.allow_spinning','0')
            self.front=ort.InferenceSession(str(path.parent/'front.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
            self.generator=ort.InferenceSession(str(path.parent/'generator_streaming.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
            if ({v.name for v in self.front.get_inputs()}!={'input_ids','ref_s','speed','token_rate','token_semitones'}
                    or {v.name for v in self.generator.get_inputs()}!={'x','style','har'}):
                raise ValueError('Unsupported streaming Kokoro graphs')
        except BaseException:
            self.close()
            raise

    def close(self):
        self.front=self.generator=self._phonemizer=self._british=self.voice=None

    def plan(self,text,speaker,cancelled):
        if speaker not in self.speakers:raise ValueError('Unavailable streaming Kokoro speaker')
        if len(text)>16384:raise TextBoundaryError('Streaming Kokoro text budget exceeded')
        pieces=[]
        remaining=text.strip()
        # Same short upper bound as ordinary Sherpa delivery. Preflight every
        # chunk/phoneme before any audio, never silently truncate a token list.
        while remaining:
            if cancelled():return []
            cut=safe_cut(remaining,60) if len(remaining)>60 else len(remaining)
            piece,remaining=remaining[:cut],remaining[cut:].lstrip()
            phones=self.phonemize(piece,british=self.speakers[speaker].startswith(('bf_','bm_')))
            if any(c not in self.vocab for c in phones):raise TextBoundaryError('Unsupported Kokoro phoneme')
            ids=[self.vocab[c] for c in phones]
            if not ids:continue
            if len(ids)>510:raise TextBoundaryError('Streaming Kokoro token budget exceeded')
            pieces.append(ids)
        return pieces

    @staticmethod
    def _run(session,inputs,cancelled):
        if cancelled():return None
        options=ort.RunOptions();finished=threading.Event()
        def monitor():
            while not finished.wait(.01):
                if cancelled():
                    options.terminate=True
                    return
        watcher=threading.Thread(target=monitor,daemon=True,name='KokoroStreamCancel')
        watcher.start()
        try:
            try:result=session.run(None,inputs,options)
            except Exception:
                if cancelled():return None
                raise
            return None if cancelled() else result
        finally:
            finished.set();watcher.join()

    def stream(self,text,cancel_check=None,speaker=None,playback_speed=1.0):
        cancelled=cancel_check or (lambda:False)
        speaker=3 if speaker is None else int(speaker)
        speed=float(playback_speed)
        if not math.isfinite(speed) or not .1<=speed<=10:raise ValueError('Invalid Kokoro playback speed')
        plan=self.plan(text,speaker,cancelled)
        complete=[];complete_bytes=0
        for ids in plan:
            if cancelled():return
            ref=self.voice[speaker,len(ids)-1]
            result=self._run(self.front,dict(input_ids=np.asarray([[0,*ids,0]],np.int64),ref_s=ref,
                speed=np.asarray([1.],np.float32),token_rate=np.ones(len(ids)+2,np.float32),
                token_semitones=np.zeros(len(ids)+2,np.float32)),cancelled)
            if result is None:return
            x,har,durations=result
            frames=x.shape[2]
            if (x.ndim!=3 or x.shape[:2]!=(1,512) or not 1<=frames<=1600
                    or har.shape!=(1,22,frames*60+1) or durations.shape!=(len(ids)+2,)
                    or not np.isfinite(x).all() or not np.isfinite(har).all()):
                raise ValueError('Invalid streaming Kokoro acoustic output')
            at=first=min(2*max(int(durations[0])-6,0),frames)
            pending=[];buffered=0;started=False
            while at<frames:
                if cancelled():return
                end=min(at+(self.first_frames if at==first else self.chunk_frames),frames)
                lo,hi=max(at-self.context_frames,0),min(end+self.context_frames,frames)
                result=self._run(self.generator,dict(x=x[:,:,lo:hi],style=ref[:,:128],
                    har=har[:,:,lo*60:hi*60+1]),cancelled)
                if result is None:return
                audio=np.asarray(result[0],dtype=np.float32).reshape(-1)
                if len(audio)<(end-lo)*300 or not np.isfinite(audio).all():raise ValueError('Invalid streaming Kokoro waveform')
                audio=audio[(at-lo)*300:(end-lo)*300]
                if at==first:
                    loud=np.flatnonzero(np.convolve(audio*audio,np.ones(240)/240,'same')>1e-5)
                    if len(loud):audio=audio[max(int(loud[0])-480,0):]
                pcm=(np.clip(audio,-1,1)*32767).astype('<i2').tobytes()
                at=end
                if cancelled():return
                pending.append(pcm);buffered+=len(pcm)//2
                # Fast Sonic consumption can exceed generator throughput; in
                # that case preserve the original complete-short-chunk reserve.
                # Normal reading starts once the 500ms opening reserve exists.
                if speed<=1.0 and (started or buffered>=self.opening_samples):
                    if cancelled():return
                    yield b''.join(pending)
                    pending=[];buffered=0;started=True
            if cancelled():return
            if pending:
                pcm=b''.join(pending)
                if speed<=1.0:yield pcm
                else:
                    complete_bytes+=len(pcm)
                    if complete_bytes>8*1024*1024:raise TextBoundaryError('Kokoro fast-playback reserve budget exceeded')
                    complete.append(pcm)
        if not cancelled() and complete:yield b''.join(complete)
