"""One shared Africa model with separate language libraries and safe updates."""
import json
from pathlib import Path
import shutil
import sys

from . import hosted_archive
from .model_updates import preserve_pocket_user_files

REVISION=1


def install(staging,previous,item,download):
    staging,previous=Path(staging),Path(previous)
    libs=Path(__file__).resolve().parents[2]/'libs'
    if str(libs) not in sys.path:
        sys.path.insert(0,str(libs))
    import sonata_africa
    import sonata_africa_starters
    if not item.get('africa_tts') or set(item['pocket_routes'])!={'fast'}:
        raise ValueError('Unexpected Africa model contract')
    staging.mkdir(parents=True,exist_ok=True)
    contract=item['pocket_routes']['fast']
    with hosted_archive.prepared(contract,download) as extracted:
        for asset in contract['files']:
            source=extracted/asset['path']
            destination=staging/asset['path']
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,destination)
    fresh=not previous.is_dir()
    base=dict(catalog_id=item['id'],engine='pocket_native',id=item['id'],
        name='Africa TTS Big Fast',pocket_family='africa',
        model_dir='onnx',tokenizer='onnx/tokenizer.model',sample_rate=24000,
        model_revision=item['model_revision'],components={'africa_tts':REVISION},
        source=item['source'],license=item['license'])
    profiles={}
    for code in sorted(sonata_africa.LANGUAGES,key=lambda code:(code!='hau',sonata_africa.LANGUAGES[code]['name'].casefold())):
        destination=sonata_africa.bank_directory(staging,code)
        destination.mkdir(parents=True,exist_ok=True)
        old=sonata_africa.bank_directory(previous,code)
        if old.is_dir():
            preserve_pocket_user_files(old,destination)
        if fresh:
            shutil.copy2(staging/'starters'/(code+'.npy'),destination/'Starter.npy')
            (destination/'Starter.pocket-voice.json').write_text(json.dumps(dict(
                revision=1,target_bundle=sonata_africa.PREFIX+code,
                target_language=sonata_africa.LANGUAGES[code]['language'],
                reference_language=sonata_africa.LANGUAGES[code]['language'],
                source='AfriSpeech Africa TTS matching default reference',license='CC BY-NC 4.0',
                source_url='https://huggingface.co/AfriSpeech/africa-tts/tree/'+sonata_africa.DATA['model_revision']+'/voices'),
                ensure_ascii=False,indent=2),encoding='utf8')
        sonata_africa_starters.repair_bank(destination,code)
        banks=sorted([*destination.glob('*.npy'),*destination.glob('*.safetensors')],key=lambda p:p.name.casefold())
        config=sonata_africa.profile(base,code)
        config['speakers']={str(i):p.stem.replace('_',' ').title() for i,p in enumerate(banks)}
        config['voice_banks']={str(i):f'languages/{code}/voices/{p.name}' for i,p in enumerate(banks)}
        filename='voice.json' if code=='hau' else 'voice-'+code+'.json'
        profiles[code]={'config':filename}
        (staging/filename).write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf8')
    main=staging/'voice.json'
    config=json.loads(main.read_text(encoding='utf8'))
    config['variants']=profiles
    main.write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf8')
    return config
