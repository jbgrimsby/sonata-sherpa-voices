"""New English recordings:Big encoder plus direct native Small audio heads.

Small receives prepared PCM,never a finished Big bank. Uses the already shipped
CPU ONNX stack;no training,extra Python runtime or live speech hook.
"""
import base64
import hashlib
import importlib.util
import json
from pathlib import Path

ADDON=Path(__file__).resolve().parents[1]
BUNDLE='en-wer-rl-6l-202610'


def supported(target):return target.get('bundle')==BUNDLE and target.get('native_english')is True


def sha(path):
    with Path(path).open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()


def definitions():
    spec=importlib.util.spec_from_file_location('_native_recording_variants',ADDON/'synthDrivers/sonata_sherpa/pocket_variants.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def validate(root):
    root=Path(root);folder=root/'native-encoders'
    if folder.is_symlink()or getattr(folder,'is_junction',lambda:False)()or folder.resolve().parent!=root.resolve():raise ValueError('Unsafe native recording encoder folder')
    manifest=json.loads((ADDON/'resources/pocket_native_encoders.json').read_text('utf8'))
    for name,row in manifest['files'].items():
        path=folder/name
        if path.is_symlink()or path.stat().st_size!=row['size']or sha(path)!=row['sha256']:raise ValueError('Native recording encoder identity mismatch')
    return folder


def create_pair(root,recording,folder,engine,cancel_check=None):
    import sys
    runtime=str(ADDON/'synthDrivers/sonata_sherpa/lib')
    if runtime not in sys.path:sys.path.insert(0,runtime)
    import numpy as np,soundfile as sf,miniaudio,onnxruntime as ort
    from sonata_pocket_reference_windows import prepare
    root,folder=Path(root),Path(folder)
    assets=validate(root)
    def check():
        if cancel_check and cancel_check():raise InterruptedError('Native Pocket recording cancelled')
    check();prepared,windows=prepare(recording,folder,cancel_check)
    def canonical(source,name):
        decoded=miniaudio.decode_file(str(source),output_format=miniaudio.SampleFormat.FLOAT32,nchannels=1,sample_rate=24000)
        value=np.frombuffer(decoded.samples.tobytes(),dtype='<f4').copy()
        if not 0<len(value)<=720000 or not np.isfinite(value).all():raise ValueError('Invalid bounded native reference PCM')
        path=folder/name;sf.write(path,value,24000,subtype='FLOAT');check();return path,value
    big,_=canonical(prepared,'native-big-reference.wav')
    # The independent short endpoint remains on the original recording grid.
    with sf.SoundFile(prepared)as source:
        signal=source.read(windows['small_end_frame'],dtype='float32',always_2d=True);rate=source.samplerate
    short=folder/'native-short-source.wav';sf.write(short,signal,rate,subtype='FLOAT')
    small,audio=canonical(short,'native-small-reference.wav')
    big_value=engine.encode_voice(str(big));check()
    if big_value.dtype!=np.float32 or big_value.ndim!=3 or big_value.shape[0]!=1 or not 0<big_value.shape[1]<=375 or big_value.shape[2]!=1024 or not np.isfinite(big_value).all():raise ValueError('Native Big encoder returned invalid conditioning')
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    options.add_session_config_entry('session.intra_op.allow_spinning','0')
    session=ort.InferenceSession(str(assets/'small-native.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
    outputs=session.run(['small_conditioning','very_small_conditioning'],{'audio':audio.reshape(1,1,-1)})
    del session;check();payloads={}
    for(size,item),value in zip(definitions().SMALL_VARIANTS.items(),outputs):
        if value.dtype!=np.float32 or value.ndim!=3 or value.shape[0]!=1 or not 0<value.shape[1]<=125 or value.shape[2]!=item['width']or not np.isfinite(value).all():raise ValueError('Native Small encoder returned invalid conditioning')
        raw=np.ascontiguousarray(value,dtype='<f4').tobytes()
        payloads[size]=dict(model_sha256=item['sha256'],width=item['width'],frames=value.shape[1],sha256=hashlib.sha256(raw).hexdigest(),data=base64.b64encode(raw).decode('ascii'))
    return big_value,payloads,big


def bind(bank,payloads):
    import numpy as np
    if set(payloads)!=set(definitions().SMALL_VARIANTS):raise ValueError('Both native Small payloads are required')
    for size,item in definitions().SMALL_VARIANTS.items():
        row=payloads[size];count=row.get('frames')
        if row.get('model_sha256')!=item['sha256']or row.get('width')!=item['width']or type(count)is not int or not 0<count<=125:raise ValueError('Invalid native recording payload contract')
        data=row.get('data')
        if not isinstance(data,str)or len(data)>1024**2:raise ValueError('Invalid native recording payload size')
        raw=base64.b64decode(data,validate=True)
        if len(raw)!=count*item['width']*4 or hashlib.sha256(raw).hexdigest()!=row.get('sha256')or not np.isfinite(np.frombuffer(raw,dtype='<f4')).all():raise ValueError('Native recording payload checksum/value mismatch')
    return dict(revision=1,source_bundle='recording',bank_sha256=sha(bank),native_variants=payloads)
