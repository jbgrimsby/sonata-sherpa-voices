"""Exact English update;normal Manager transaction and authenticated assets."""
import importlib.util
import json
from pathlib import Path
import shutil
import re

from . import pocket_wer_rl,pocket_routes,pocket_sizes,hosted_archive

MODEL_ID='pocket-tts-native-english_2026-04-int8'


def require_inactive(previous,get_synth):
    """Do not replace a model under an active engine holding April state."""
    synth=get_synth()
    if synth is None or getattr(synth,'name',None)!='sonata_sherpa':return
    voice=getattr(getattr(getattr(synth,'tts',None),'speech_options',None),'voice',None)
    location=getattr(voice,'location',None)
    if location is None:raise ValueError('Could not verify active Sonata model;select another synthesizer before this update')
    if Path(location).resolve()==Path(previous).resolve():raise ValueError('Select another voice model or synthesizer before updating active Pocket English;no banks have been changed')


def entry(fast_manifest,standard_manifest,fast_url,standard_url,native_url=None):
    """Only authenticated manifests/locations;does not publish a download offer."""
    row=pocket_wer_rl.catalog_entry(fast_manifest,fast_url)
    expected=json.loads((Path(__file__).resolve().parents[2]/'resources/pocket_wer_standard_files.json').read_text('utf8'))
    if standard_manifest!=expected:raise ValueError('Pocket standard upgrade identity mismatch')
    if not standard_url.startswith(('https://','file:///')):raise ValueError('Pocket standard source must be authenticated local or authorized release')
    standard=[dict(asset,url=standard_url.rstrip('/')+'/'+asset['path'])for asset in expected['files']]
    row.update(id=MODEL_ID,name='Pocket English',pocket_english_upgrade=1,english_sizes=True,
        model_revision=pocket_wer_rl.REVISION+'+english-wer-rl-upgrade-v1',
        url=fast_url.rstrip('/')+'/bundle.json',
        required_components={'english_sizes':4,'pocket_bank_upgrade':1,'pocket_fastdec':2},
        quality='Big / Big Fast / Small / Very small',
        description='Updates an existing April English library transactionally;verified converted Big banks and preserved native Small payloads replace obsolete April data. Legacy KV-only states require rebuilding first.')
    row['pocket_routes']['standard']=dict(quality='Big standard INT8;WER-RL',files=standard)
    row['required_files']={('onnx/'if name=='fast'else'standard-onnx/')+a['path']:a['size']for name,route in row['pocket_routes'].items()for a in route['files']}
    row['required_files'].update({'small/'+size+'/'+name:count for size,model in pocket_sizes.definitions(Path(__file__).resolve().parents[2]).SMALL_VARIANTS.items()for name,count in (('model.safetensors',model['bytes']),('tokenizer.model',59339),('config.json',0))})
    row['required_files'].update({name:0 for name in ('voice-big-standard.json','voice-small.json','voice-very-small.json')})
    row.update(voice_cloning=True,speakers=2,replaces_catalog_ids=['pocket-tts-native-int8'])
    if native_url is not None:
        if not native_url.startswith(('https://','file:///')):raise ValueError('Invalid native encoder location')
        native=json.loads((Path(__file__).resolve().parents[2]/'resources/pocket_native_encoders.json').read_text('utf8'))
        row['native_encoders']=dict(files=[dict(path=name,size=v['size'],sha256=v['sha256'],url=native_url.rstrip('/')+'/'+name)for name,v in native['files'].items()])
        row['native_recording']=1;row['required_components']['native_recording']=1
        row['required_files'].update({'native-encoders/'+name:v['size']for name,v in native['files'].items()})
        row['model_revision']=pocket_wer_rl.REVISION+'+english-wer-rl-native-v2'
        row['description']='English WER-RL update with direct Big and Small recording encoders,one shared voice library and transactional April bank migration. Existing saved choices are preserved.'
    return row


def archive_entry(archives):
    """Use exact ZIP bytes plus per-member identities;never weaken either."""
    if set(archives)!={'fast','standard','native'}:raise ValueError('Incomplete English archive set')
    for row in archives.values():
        if not isinstance(row.get('url'),str)or not row['url'].startswith(('https://','file:///'))or type(row.get('size'))is not int or row['size']<=0 or not re.fullmatch('[0-9a-f]{64}',row.get('sha256','')):raise ValueError('Unpinned English archive')
    addon=Path(__file__).resolve().parents[2]
    row=entry(json.loads((addon/'resources/pocket_wer_rl_files.json').read_text('utf8')),
        json.loads((addon/'resources/pocket_wer_standard_files.json').read_text('utf8')),
        archives['fast']['url'],archives['standard']['url'],archives['native']['url'])
    for name in ('fast','standard'):
        row['pocket_routes'][name]['model_archive']=dict(archives[name])
        for asset in row['pocket_routes'][name]['files']:asset.pop('url',None)
    row['native_encoders']['model_archive']=dict(archives['native'])
    for asset in row['native_encoders']['files']:asset.pop('url',None)
    row['url']=archives['fast']['url']
    return row


def release_entry():
    addon=Path(__file__).resolve().parents[2]
    return archive_entry(json.loads((addon/'resources/pocket_english_release.json').read_text('utf8'))['archives'])


def migration(addon):
    spec=importlib.util.spec_from_file_location('_manager_pocket_bank_upgrade',Path(addon)/'libs/sonata_pocket_bank_upgrade.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def install(addon,staging,previous,item,download,legacy_library=None):
    addon,staging,previous=Path(addon),Path(staging),Path(previous)
    if item.get('id')!=MODEL_ID or item.get('pocket_english_upgrade')!=1:raise ValueError('Invalid Pocket English upgrade identity')
    upgrading=(previous/'voice.json').is_file()
    if previous.exists()and not upgrading and any(previous.iterdir()):raise ValueError('Existing Pocket folder has no supported profile;original data retained for explicit recovery')
    if not upgrading and not item.get('native_recording'):raise ValueError('Pocket English upgrade requires its existing installed April model')
    # Revalidate pins even if the caller did not use entry().
    fast=json.loads((addon/'resources/pocket_wer_rl_files.json').read_text('utf8'))
    standard=json.loads((addon/'resources/pocket_wer_standard_files.json').read_text('utf8'))
    for name,manifest in(('fast',fast),('standard',standard)):
        actual=[{k:a[k]for k in('path','size','sha256')}for a in item['pocket_routes'][name]['files']]
        if actual!=manifest['files']:raise ValueError('Unverified English upgrade files')
    old=json.loads((previous/'voice.json').read_text('utf8'))if upgrading else dict(engine='pocket_native',language='en_US',display_language='English',speakers={},default_speaker=0,sample_rate=24000)
    if upgrading and old.get('pocket_bundle')not in('english_2026-04',pocket_wer_rl.BUNDLE):raise ValueError('This exact migration only accepts its known English checkpoints')
    sources=migration(addon).preflight(addon,previous,legacy_library)if upgrading else None
    if not upgrading and legacy_library is not None:
        external=migration(addon).legacy(addon).external_snapshot(legacy_library)
        if external and any(Path(r['name']).suffix.lower()in('.npy','.safetensors')for r in external['files']):
            raise ValueError('Legacy shared banks need their installed April encoder or explicit original-recording rebuild')
    # Unknown nested user data is copied opaquely and journaled,not discarded.
    for path in(previous.iterdir()if upgrading else()):
        if path.is_symlink()or getattr(path,'is_junction',lambda:False)():raise ValueError('Redirected Pocket source is not an owned upgrade target')
    folders=pocket_routes.install(staging,item['pocket_routes'],download)
    if item.get('native_recording'):
        contract=item['native_encoders'];expected=json.loads((addon/'resources/pocket_native_encoders.json').read_text('utf8'))['files']
        if {a['path']:dict(size=a['size'],sha256=a['sha256'])for a in contract['files']}!=expected:raise ValueError('Native encoder manifest identity mismatch')
        folder=staging/'native-encoders';folder.mkdir()
        if contract.get('model_archive'):
            with hosted_archive.prepared(contract,download)as prepared:
                for row in contract['files']:shutil.copyfile(prepared/row['path'],folder/row['path'])
        else:
            for row in contract['files']:
                download(row['url'],folder/row['path'],row['sha256'])
                if(folder/row['path']).stat().st_size!=row['size']:raise ValueError('Native encoder file size mismatch')
    shared=pocket_sizes.definitions(addon);decoder=pocket_sizes.fastdec(addon)
    for size,definition in shared.SMALL_VARIANTS.items():
        folder=staging/'small'/size;folder.mkdir(parents=True,exist_ok=True)
        assets=[('model.safetensors',definition['sha256'],definition['bytes'],f"{shared.PUBLIC_REVISION}/languages/{definition['bundle']}/model.safetensors"),
            ('tokenizer.model',shared.TOKENIZER_SHA256,59339,f"{shared.TOKENIZER_REVISION}/languages/{definition['bundle']}/tokenizer.model")]
        for name,digest,size_bytes,remote in assets:
            if not decoder.reuse_file([previous],'small/'+size+'/'+name,folder/name,digest,size_bytes):download('https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/'+remote,folder/name,digest)
            if (folder/name).stat().st_size!=size_bytes:raise ValueError('Small model size mismatch')
        shutil.copyfile(addon/'resources/pocket_small'/(size+'.json'),folder/'config.json')
    if upgrading:journal=migration(addon).prepare(addon,previous,staging,external=legacy_library,expected_sources=sources)
    else:
        from . import pocket_english_starters
        banks=pocket_english_starters.install(addon,staging)
        old['speakers']={str(i):p.stem for i,p in enumerate(banks)}
        old['voice_banks']={str(i):'voices/'+p.name for i,p in enumerate(banks)}
        journal=migration(addon).existing(staging,staging)
    config=dict(old,catalog_id=MODEL_ID,id=MODEL_ID,name='Pocket English',pocket_bundle=pocket_wer_rl.BUNDLE,
        pocket_runtime='cpp',pocket_size='big',model_dir='onnx',tokenizer='onnx/tokenizer.model',
        model_revision=item['model_revision'],english_sizes=4,pocket_bank_upgrade=1,
        components={**old.get('components',{}),'english_sizes':4,'pocket_bank_upgrade':1,'pocket_fastdec':2})
    config.update(license=item.get('license',''),source=item.get('source',''))
    if item.get('native_recording'):config['native_recording']=1;config['components']['native_recording']=1
    config.pop('pocket_route',None);config.pop('pocket_primary_route',None)
    entries={'big-standard':{'config':'voice-big-standard.json'},'big':{'config':'voice.json'},'small':{'config':'voice-small.json'},'very-small':{'config':'voice-very-small.json'}}
    config['variants']=entries
    for size,entry in entries.items():
        value=dict(config,pocket_size=size)
        if size=='big-standard':value.update(model_dir='standard-onnx',tokenizer='standard-onnx/tokenizer.model',quality='Big')
        elif size=='big':value['quality']='Big Fast'
        else:
            definition=shared.SMALL_VARIANTS[size]
            value.update(pocket_bundle=definition['bundle'],pocket_runtime='rust',model_dir='small/'+size,tokenizer='small/'+size+'/tokenizer.model',quality=definition['name'])
        (staging/entry['config']).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n','utf8')
    profiles={'voice.json','voice-big-standard.json','voice-big-very-fast.json','voice-small.json','voice-very-small.json'}
    for path in(previous.iterdir()if upgrading else()):
        if path.is_file()and path.name not in profiles and path.name!='pocket-bank-upgrade.json':
            if not(staging/path.name).exists():shutil.copyfile(path,staging/path.name)
    migration(addon).validate(staging)
    return journal
