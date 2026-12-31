"""Atomic installs for explicit,unlisted language-backend contracts only."""
import hashlib,json,re,shutil,tempfile
from pathlib import Path,PurePosixPath
from .provider_contracts import load
definition=load('sonata_language_backends1211').definition
from .model_updates import promote_model_staging,preserve_pocket_user_files

def install(item,voices,download,progress=lambda percent:None):
    if item.get('qualified_language_backend')is not True:raise ValueError('Not a qualified language backend request')
    spec=definition(item.get('id'));profile=spec['profile'];files=spec['files']
    # Ignore all caller-supplied file lists,profiles/URLs. Only the fixed source
    # contract above can create a candidate installation;not a general importer.
    if not files or profile['id']!=item['id']:raise ValueError('Invalid language backend identity')
    normalized=set()
    for name,asset in files.items():
        path=PurePosixPath(name)
        if(path.is_absolute()or'..'in path.parts or'\\'in name or':'in name or path.as_posix()!=name
           or name.casefold()in normalized or not asset['url'].startswith('https://')
           or not re.fullmatch('[0-9a-f]{64}',asset['sha256'])or not isinstance(asset['size'],int)or asset['size']<1):
            raise ValueError('Unsafe language-backend asset contract')
        normalized.add(name.casefold())
    voices=Path(voices).resolve();voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+profile['id']);staging=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,asset)in enumerate(files.items()):
            target=staging/name;target.parent.mkdir(parents=True,exist_ok=True)
            download(asset['url'],target,asset['sha256'])
            if target.stat().st_size!=asset['size']:raise ValueError('Language-backend size mismatch:'+name)
            with target.open('rb')as source:
                if hashlib.file_digest(source,'sha256').hexdigest()!=asset['sha256']:raise ValueError('Language-backend checksum mismatch:'+name)
            progress(int(85*(index+1)/len(files)))
        if profile['id']=='pocket-farsi-v2-public':
            materialize=load('sonata_persian_public').materialize
            materialize(staging,staging/'public/voices/hello.f32.bin')
            if destination.exists():
                previous=json.loads((destination/'voice.json').read_text('utf8'))
                if(previous.get('id')!=profile['id']or previous.get('pocket_bundle')!=profile['pocket_bundle']):
                    raise ValueError('Cannot migrate banks from a different Persian checkpoint')
                # Same established Pocket preservation rule,BEFORE promotion;
                # preserve old voices even when a user reused a starter name.
                preserve_pocket_user_files(destination/'voices',staging/'voices')
        (staging/'voice.json').write_text(json.dumps(profile,ensure_ascii=False,indent=2),'utf8')
        (staging/'SONATA-SOURCE-NOTICES.txt').write_text(profile['source']+'\n\n'+profile['license']+'\n','utf8')
        # No NumPy,ORT or helper-native reader in NVDA's UI process.
        # Runtime/profile graph checks occur when the selected helper loads it.
        promote_model_staging(staging,destination);progress(100);return destination
    finally:
        if staging.exists():shutil.rmtree(staging)
