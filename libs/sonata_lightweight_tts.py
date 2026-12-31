"""Pure pinned Klein/Apptor profile contracts; models are separate downloads."""
import json
from pathlib import Path
DATA=json.loads((Path(__file__).resolve().parents[1]/'resources/lightweight-tts-models.json').read_text('utf8'))['models']

def offers():
    result=[]
    for identity,spec in DATA.items():
        langs=spec['languages'];names=[n for row in langs.values() for n in row['speakers'].values()]
        required={n:v['size'] for n,v in spec['files'].items()}
        if len(langs)>1:required.update({'voice-'+lang+'.json':0 for lang in langs})
        result.append(dict(id=identity,name=spec['name'],engine=spec['engine'],
            language=', '.join(v['name'] for v in langs.values()),lang=next(iter(langs.values()))['tag'],
            languages=[tag for row in langs.values() for tag in row['tags']],
            quality='74 fixed voices, alternate Apptor frontend'if spec['pipeline']=='erdapfel_apptor_onnx'else'Tiny Austrian, raw two-graph CPU'if spec['pipeline']=='apptor_at_onnx'else'Flash, three language variants' if len(langs)>1 else 'Tiny, default Vocos filter',
            speakers=len(names),speaker_names=names,lightweight_native=True,
            model_revision=spec['revision'],required_components={'lightweight':spec['revision']},
            required_files=required,url=spec['url'],source=spec['source'],license=spec['license'],
            notes='CPU ONNX; alternate Apache Apptor frontend, Austrian style 1.0; AT is not a speaker.'if spec['pipeline']=='erdapfel_apptor_onnx'else'CPU ONNX; no PyTorch. Language is selected in Variant, fixed voice in Speaker.' if len(langs)>1 else 'CPU ONNX; no PyTorch. Select F2 or M2 in Speaker.'))
    return result

def profile(identity,language):
    spec=DATA[identity];row=spec['languages'][language]
    return dict(id=identity+'-'+language,catalog_id=identity,catalog_engine=spec['engine'],name=spec['name'],
        engine='phoonnx',pipeline=spec['pipeline'],language=row['tag'],languages=row['tags'],
        display_language=row['name'],lightweight_language=language,language_switch_group=identity,
        model='encoder.onnx' if spec['pipeline']in('klein_onnx','erdapfel_apptor_onnx') else 'model.onnx',model_config='model.json',
        sample_rate=24000,speakers=row['speakers'],default_speaker=spec.get('default_speaker',int(next(iter(row['speakers'])))),
        model_revision=spec['revision'],components={'lightweight':spec['revision']},
        quality=row['name'],source=spec['source'],license=spec['license'])
