"""Unlisted source candidate;hosting requires separate publication approval.

Use the existing native Pocket installer,not a new backend or a fake public URL.
The caller supplies an authenticated local/release file manifest. No default
catalog entry is returned until actual published asset URLs are authorized.
"""
from pathlib import Path,PurePosixPath
import json
import re

MODEL_ID='pocket-tts-native-en-wer-rl-6l-int8'
BUNDLE='en-wer-rl-6l-202610'
REVISION='64d365c78d353ddeadadf12dd2a2baaeeb7ae602'
CHECKPOINT_SHA256='6ab9e0744a4f466f8600269cd5c079efc59f4f4d7eaf937af92515c687c64c50'
REQUIRED=frozenset(('flow_lm_main_int8.onnx','flow_lm_main-per-channel-int8.onnx.data',
    'flow_lm_flow_int8.onnx','flow_lm_flow_int8.onnx.data','mimi_decoder_int8.onnx',
    'mimi_decoder_int8.onnx.data','mimi_encoder.onnx','text_conditioner.onnx',
    'tokenizer.model','bos_before_voice.npy','bundle.json','NOTICE.txt'))


def catalog_entry(manifest,base_url):
    """Explicit private/source integration contract;never an automatic offer."""
    if manifest.get('model_revision')!=REVISION or manifest.get('checkpoint_sha256')!=CHECKPOINT_SHA256:
        raise ValueError('Pocket WER-RL checkpoint identity mismatch')
    expected=json.loads((Path(__file__).resolve().parents[2]/'resources/pocket_wer_rl_files.json').read_text('utf8'))
    if manifest!=expected:
        raise ValueError('Pocket WER-RL conversion file identity mismatch')
    if not isinstance(base_url,str) or not base_url.startswith(('https://','file:///')):
        raise ValueError('An authenticated local or authorized release location is required')
    rows=manifest['files']
    if len(rows)!=len(REQUIRED) or {r['path'] for r in rows}!=REQUIRED:
        raise ValueError('Incomplete Pocket WER-RL file contract')
    files=[]
    for row in rows:
        name=row['path']
        if PurePosixPath(name).name!=name or not re.fullmatch('[0-9a-f]{64}',row.get('sha256','')) or type(row.get('size')) is not int or row['size']<=0:
            raise ValueError('Unpinned Pocket WER-RL file')
        files.append(dict(row,url=base_url.rstrip('/')+'/'+name))
    return dict(id=MODEL_ID,name='Pocket English WER-RL',language='English',lang='en-us',
        engine='pocket_native',native_pocket=True,quality='Big Fast;December WER-RL',pocket_bundle=BUNDLE,
        model_revision=REVISION+'+sonata-per-channel-int8-v1',
        pocket_routes={'fast':dict(quality='Big Fast;December WER-RL',files=files)},
        license='Kyutai model/derived ONNX weights:CC BY4.0. See installed NOTICE.txt. Public starter sources keep their own notices.',
        source='Kyutai english_2026-10_wer_rl,December3 release;Sonata per-channel INT8 conversion using the retained VolgaGerm/PocketTTS.cpp exporter.',
        description='Separate optional English checkpoint. Existing English defaults and banks are unchanged. Uses model-local conditioning;re-encode an original recording for this checkpoint,do not copy April projected banks/KV caches. Publisher-paired SentencePiece reads literal special-token spellings as text rather than injecting JSON AddedToken IDs.')
