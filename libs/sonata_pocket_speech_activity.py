"""Bounded CPU speech probabilities for reference selection,not transcription.

Silero VAD v6 asset and batching contract from faster-whisper v1.2.1.
Copyright (c) 2020-present Silero Team; (c) 2023 SYSTRAN. MIT licences
and exact asset provenance are retained in resources/pocket_vad/.
Imported ONLY inside the deadline-contained private preparation process.
"""
from pathlib import Path
import hashlib

MODEL_SHA256='4cbf549b8326f60f80f2536d9eefeb450a9abe83365a098031c89719f1be17d2'

def probabilities(signal,rate):
    import sys
    import numpy as np
    import onnxruntime as ort
    root=Path(__file__).resolve().parents[1]
    model=root/'resources/pocket_vad/silero_vad_v6.onnx'
    if model.stat().st_size!=1245151 or hashlib.sha256(model.read_bytes()).hexdigest()!=MODEL_SHA256:
        raise ValueError('Pocket speech detector is missing or damaged')
    if signal.ndim!=2 or signal.shape[1]not in(1,2)or not 8000<=rate<=96000 or len(signal)>60*rate:
        raise ValueError('Invalid bounded speech detector input')
    sys.path.insert(0,str(root/'synthDrivers/sonata_sherpa/lib'))
    import miniaudio
    options=ort.SessionOptions();options.intra_op_num_threads=1;options.inter_op_num_threads=1
    options.enable_cpu_mem_arena=False;options.log_severity_level=3
    session=ort.InferenceSession(str(model),sess_options=options,providers=['CPUExecutionProvider'])
    if [x.name for x in session.get_inputs()]!=['input','h','c']:
        raise ValueError('Unexpected Pocket speech detector graph')
    combined=None
    # Never average antiphase stereo into false silence. Either channel speech
    # protects the source boundary. Resampling is DETECTOR ONLY,not saved PCM.
    for channel in range(signal.shape[1]):
        raw=np.ascontiguousarray(signal[:,channel],dtype='float32')
        converted=miniaudio.convert_frames(miniaudio.SampleFormat.FLOAT32,1,rate,raw.tobytes(),
            miniaudio.SampleFormat.FLOAT32,1,16000)
        audio=np.frombuffer(converted,dtype='float32')
        audio=np.pad(audio,(0,(-len(audio))%512))
        frames=audio.reshape(-1,512)
        context=np.zeros((len(frames),64),dtype='float32')
        context[1:]=frames[:-1,-64:]
        batch=np.concatenate((context,frames),axis=1)
        h=np.zeros((1,1,128),dtype='float32');c=np.zeros_like(h)
        p,h,c=session.run(None,{'input':batch,'h':h,'c':c})
        p=np.asarray(p,dtype='float32').reshape(-1)
        if len(p)!=len(frames)or not np.isfinite(p).all()or np.any((p<0)|(p>1)):
            raise ValueError('Invalid Pocket speech detector result')
        combined=p if combined is None else np.maximum(combined,p)
    return combined
