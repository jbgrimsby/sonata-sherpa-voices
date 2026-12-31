"""Pinned PAWP Nepali model/data contract; no inference or synth imports."""
import hashlib
from pathlib import Path

MODEL_ID='pawp-tts-v3-ne-exp015a'
HF_REVISION='dfe0fd6f3034e498025844035fe92c68dbc1efea'
CODE_REVISION='4c61307ecefeb1ea42452f2575fc3f80514c5742'
MODEL_REVISION='pawp-ne-'+HF_REVISION[:8]+'-front-'+CODE_REVISION[:8]+'-v1'
ASSETS={
    "onnx/pawp_ne_encoder_dur.onnx": [
        1277724,
        "7788de9547521b9dce84817c86155c8c57c201f830de7bf28804069791481613",
        "https://huggingface.co/Firoj112/pawp-tts-1.5m/resolve/dfe0fd6f3034e498025844035fe92c68dbc1efea/onnx/pawp_ne_encoder_dur.onnx"
    ],
    "onnx/pawp_ne_frame_decoder.onnx": [
        4007906,
        "7cc4cc796689e3fc2bbeba71dcede0048e95046b5fb680f2b3ff0a5dbfda3a92",
        "https://huggingface.co/Firoj112/pawp-tts-1.5m/resolve/dfe0fd6f3034e498025844035fe92c68dbc1efea/onnx/pawp_ne_frame_decoder.onnx"
    ],
    "onnx/pawp_ne_progress.npz": [
        2042,
        "f1340e6a71ddab0529633dca4a9bb4ccc69e5bf8c82309bbad6453037dd9b12e",
        "https://huggingface.co/Firoj112/pawp-tts-1.5m/resolve/dfe0fd6f3034e498025844035fe92c68dbc1efea/onnx/pawp_ne_progress.npz"
    ],
    "MODEL_LICENSE.md": [
        1796,
        "596730a87623e740864049260a69d2bf1a7d4b23b0653ebc5f15a8103b08fb69",
        "https://huggingface.co/Firoj112/pawp-tts-1.5m/resolve/dfe0fd6f3034e498025844035fe92c68dbc1efea/LICENSE"
    ],
    "NOTICE": [
        565,
        "c5fa19b54bd2527674803fdf7d3af88d670388238aec06e9075315d85d2adf72",
        "https://huggingface.co/Firoj112/pawp-tts-1.5m/resolve/dfe0fd6f3034e498025844035fe92c68dbc1efea/NOTICE"
    ],
    "data/lexicon/ne_lexicon_v1/ne_lexicon.tsv": [
        15168792,
        "ceb9801297586bb3d137a6ccdae88d62c65884202455ae3acf73145c086e2fec",
        "https://raw.githubusercontent.com/Firojpaudel/PAWP_TTS/4c61307ecefeb1ea42452f2575fc3f80514c5742/data/lexicon/ne_lexicon_v1/ne_lexicon.tsv"
    ],
    "data/lexicon/ne_lexicon_v1/ne_heteronyms.tsv": [
        41678,
        "3a2fc503ea6179f140fa33f32bd04b08aee8b46558e90c2016de145cd69f113a",
        "https://raw.githubusercontent.com/Firojpaudel/PAWP_TTS/4c61307ecefeb1ea42452f2575fc3f80514c5742/data/lexicon/ne_lexicon_v1/ne_heteronyms.tsv"
    ]
}
TERMS=('PAWP-TTS v3 EXP-015a Nepali by Firoj Paudel (2026), '
       'https://github.com/Firojpaudel/PAWP_TTS. Model graphs and pronunciation '
       'lexicon CC BY 4.0; retain attribution, licence and change notices. '
       'Inference/frontend code Apache-2.0, bundled separately with NOTICE. '
       'One fixed publisher target voice; Nepali only, not the separate English '
       'graph, bilingual support or voice cloning. Native pronunciation and '
       'naturalness not independently graded; feedback welcome. First PCM '
       'arrival is not necessarily first audible speech. No endorsement or warranty.')

def profile():
    return dict(id=MODEL_ID,catalog_id=MODEL_ID,catalog_engine='PAWP',name='PAWP Nepali',
        engine='phoonnx',pipeline='pawp_ne_onnx',model='onnx/pawp_ne_encoder_dur.onnx',
        model_revision=MODEL_REVISION,language='ne_NP',languages=['ne_NP'],
        display_language='Nepali',quality='v3 EXP-015a CPU',sample_rate=24000,
        speakers={'0':'Publisher target voice'},default_speaker=0,
        components={'pawp_ne':1},license=TERMS,source='Firoj Paudel; PAWP-TTS')

def catalog_entry():
    value=profile()
    value.update(engine='PAWP',language='Nepali',lang='ne',speakers=1,
        speaker_names=['Publisher target voice'],pawp_native=True,
        url='https://huggingface.co/Firoj112/pawp-tts-1.5m',
        required_components={'pawp_ne':1},
        required_files={name:data[0] for name,data in ASSETS.items()},
        download_size=sum(data[0] for data in ASSETS.values()))
    return value

def verify(root):
    root=Path(root).resolve()
    for name,(size,digest,_) in ASSETS.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size!=size:
            raise ValueError('Missing/invalid PAWP asset: '+name)
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:
                raise ValueError('PAWP checksum mismatch: '+name)
