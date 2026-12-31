"""Exact Ovoz v1 CPU artifact/frontend contract,independent of retired PiperCV."""
import hashlib
from pathlib import Path

MODEL_ID='ovoz-tts-v1-uz'
REVISION='6db443b3c1984bcdf5a8f026af08c02c19206851'
MODEL_REVISION='ovoz-6db443b3-sonata1'
BASE='https://huggingface.co/ali10x/ovoz-tts-v1/resolve/'+REVISION+'/'
ASSETS={
 'model.onnx':(21355811,'5dda4e4d24a0079c1c0fc4a0800e7ee87bffdfeb1cbb394a75830224f7806574',BASE+'ovoz-tts-v1.onnx'),
 'model.json':(757,'2d414e3aba808438db217c5afa3294d6591382e5b62b25a5fa909e0cd1984ed6',BASE+'ovoz-tts-v1.json'),
 'uz-frontend.mjs':(17039,'3a4138e5e678533ceb5c90320b91356c20c63ae8ffe293f4b190e60cb95ac570',BASE+'uz-frontend.mjs'),
 'MODEL_CARD.md':(2810,'1da63aeb03800fce43f61f9295757c63b8dff196f62220327f6d2cbd4001a3ed',BASE+'README.md'),
 'LICENSE':(11358,'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30',BASE+'LICENSE')}
TERMS=('Ovoz TTS v1 by OvozAI/Ali Toshmatov (ali10x),Apache License2.0 model/code;'
       'retain the pinned LICENSE and MODEL_CARD.md. Published single fixed Uzbek '
       'voice,not the withdrawn Piper CommonVoice Uzbek model. Training corpus '
       'and base checkpoint are not identified by the pinned publisher card;'
       'no independent rights-clearance or endorsement claim. Sonata adapts '
       'the frontend to leave numeric ownership in its driver and rejects '
       'unsupported surviving numeric/sign input rather than losing it. '
       'Finite plain decimals(up to3fraction digits) and percentages use '
       'publisher words;other structured fields keep existing policy/limits. '
       'Native pronunciation,naturalness and live NVDA acceptance ungraded;'
       'feedback welcome. First captured PCM is not necessarily first heard speech.')


def profile():
    return dict(id=MODEL_ID,catalog_id=MODEL_ID,catalog_engine='Ovoz',name='Ovoz Uzbek',
        engine='phoonnx',pipeline='ovoz_onnx',model='model.onnx',model_revision=MODEL_REVISION,
        language='uz_UZ',languages=['uz_UZ'],display_language='Uzbek',quality='v1 CPU preview',
        sample_rate=24000,speakers={'0':'Publisher fixed voice'},default_speaker=0,
        components={'ovoz':1},license=TERMS,source='OvozAI / Ali Toshmatov; ali10x/ovoz-tts-v1')


def catalog_entry():
    row=profile()
    row.update(engine='Ovoz',language='Uzbek',lang='uz',speakers=1,
        speaker_names=['Publisher fixed voice'],speaker_ids=[0],ovoz_native=True,
        url='https://huggingface.co/ali10x/ovoz-tts-v1',required_components={'ovoz':1},
        required_files={name:size for name,(size,_,_) in ASSETS.items()},
        download_size=sum(size for size,_,_ in ASSETS.values()))
    return row


def verify(root):
    root=Path(root).resolve()
    for name,(size,digest,_) in ASSETS.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size!=size:
            raise ValueError('Missing/outside Ovoz asset: '+name)
        with path.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest()!=digest:
                raise ValueError('Ovoz checksum mismatch: '+name)
