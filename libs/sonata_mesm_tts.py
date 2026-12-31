"""Pinned native Mesm ONNX models, not browser engines or cloning banks."""
import json
from pathlib import Path

DATA=json.loads((Path(__file__).resolve().parents[1]/'resources/mesm-models.json').read_text('utf8'))
REVISION=DATA['revision']
PREFIX='mesm-'


def key(identity):
    value=str(identity or '').removeprefix(PREFIX)
    if str(identity or '')!=PREFIX+value or value not in DATA['models']:
        raise ValueError('Unknown Mesm model')
    return value


def assets(model):
    row=DATA['models'][model]
    result={'model.onnx':dict(url=f"https://huggingface.co/{DATA['repo']}/resolve/{REVISION}/{row['path']}",
        bytes=row['bytes'],sha256=row['sha256'])}
    result.update(DATA['common'])
    return result


def profile(model):
    row=DATA['models'][model];heart=model.startswith('heart-')
    return dict(id=PREFIX+model,catalog_id=PREFIX+model,catalog_engine='Mesm TTS',
        name='Mesm Heart'if heart else'Mesm '+row['speaker'],engine='kokoro_misaki',
        language='en_US',languages=['en_US','en_GB'],display_language='English',
        quality=model.split('-',1)[1]if heart else'Native ONNX',
        model='model.onnx',tokens='tokens.txt',fixed_voice=True,voice_input=False,
        sample_rate=24000,speakers={'0':row['speaker']},default_speaker=0,
        # Accent is in the learned voice. All were trained with US Misaki IDs,
        # including UK-labelled voices; never choose the frontend by that label.
        speaker_accents={'0':'us'},speaker_languages={'0':'en-us'},
        mesm_key=model,mesm_revision=REVISION,model_revision=REVISION,
        mesm_voice_accent=row['accent'],license='Apache-2.0')


def offers():
    result=[]
    for model,row in DATA['models'].items():
        heart=model.startswith('heart-')
        result.append(dict(id=PREFIX+model,name=('Mesm Heart '+model.split('-',1)[1])if heart else'Mesm '+row['speaker'],
            engine='Mesm TTS',language='English',languages=['en_US','en_GB'],lang='en-us',speakers=1,
            speaker_names=[row['speaker']],fixed_voice=True,mesm_native=True,
            quality=f"{row['params']/1e6:.2f}M, native ONNX"+(', INT8 compute'if heart else', FP32 compute'),
            model_revision=REVISION,required_files={**{name:a['bytes']for name,a in assets(model).items()},'tokens.txt':0,'voice.json':0},
            required_components={'mesm_native':1},
            url='https://huggingface.co/'+DATA['repo'],license='Apache-2.0',
            source='mesmer.tools; Heart descends from Paradee-8M v1.1/Kokoro-82M; other models distilled from Phonon-31M and the credited public Gradium voices. See downloaded NOTICE.',
            notes='One fixed synthetic voice per graph; no cloning. Native CPU ONNX and the existing US Misaki frontend. Heart builds share one Voice with size/build Variants; accents are not language variants. Native listening remains separate from automated content checks.'))
    return result


def level(config):
    if config.get('mesm_key') is None:return None
    model=key(config.get('catalog_id'));row=DATA['models'][model]
    if (config.get('mesm_key')!=model or config.get('mesm_revision')!=REVISION
            or config.get('engine')!='kokoro_misaki' or config.get('fixed_voice') is not True
            or config.get('voice_input') is not False or config.get('speakers')!={'0':row['speaker']}):
        raise ValueError('Mesm model/speaker contract mismatch')
    return float(row['gain_db'])
