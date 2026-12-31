"""Exact shared Tuga graph and installed style identities;no synthesis/imports."""
from functools import lru_cache
import hashlib
from pathlib import Path

FAMILY='phoonnx-tuga-kokoro-pt'
REVISION='28bd1e724a5f29b8dfe226730a21f1862d065823'
BASE='https://huggingface.co/OpenVoiceOS-Model-Exports/styletts2-pt_pt_x_lisbon-tuga_kokoro-tugaphone/resolve/'+REVISION
MODEL_SHA='e02d177fea31836ce76b99a42a9de73fda8ee4adefac7dff3e1f3a2047144198'
CONFIG_SHA='8864ea586d3abf6c4d942bfa9254f41d5bee3d30f127a1da34389f99509de4e9'
OLD_CONFIG_SHA='33436cff694f5db26feffd4e69230896ea39da72de718e4011eff1822ffd8358'
BANK_BASE='https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/1939ad2a8e416c0acfeecc08a694d14ef25f2231/voices/'
BANKS={
 'tuga':('Tuga',BASE+'/voices/tuga.bin','6b91a570c1fe57d4af8ddde39a37d0fb3ebfcdfad7a8621ca0479ae18f53e3c3'),
 'alex':('Alex',BANK_BASE+'pm_alex.bin','0175c753f59c54e7fd5a995bedef0c5ff2fb67e0043dd3dcb2ae74ec2acbeb2a'),
 'santa':('Santa',BANK_BASE+'pm_santa.bin','8b012db3185778afe2e45a62cbad69db73021774fe68dda634bcc748a982eede'),
 'adam':('Adam',BANK_BASE+'am_adam.bin','162b035ed91cfc48b6046982184c645f72edcdd1b82843347f605d7bf7b15716'),
}


@lru_cache(maxsize=32)
def _hash(path,size,mtime):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def digest(path):
    path=Path(path).resolve();stat=path.stat()
    return _hash(str(path),stat.st_size,stat.st_mtime_ns)


def bind(metadata,root):
    """Do not group an unknown graph/bank merely because its label matches."""
    metadata.pop('_tuga_bank',None)
    catalog=metadata.get('catalog_id','')
    slug=catalog.removeprefix(FAMILY+'-')
    if (catalog!=FAMILY+'-'+slug or slug not in BANKS or metadata.get('engine')!='phoonnx'
            or metadata.get('shared_model_id')!='tuga-kokoro-pt'
            or metadata.get('phoneme_type')!='tugaphone' or metadata.get('alphabet')!='ipa'):
        return False
    try:
        model=Path(root)/metadata['model'];config=Path(root)/metadata['model_config'];style=Path(root)/metadata['style']
        if (digest(model)!=MODEL_SHA or digest(config) not in (CONFIG_SHA,OLD_CONFIG_SHA)
                or digest(style)!=BANKS[slug][2]):return False
    except (OSError,KeyError,ValueError):return False
    metadata['_tuga_bank']=slug
    metadata['speakers']={'0':BANKS[slug][0]}
    return True


def bank(metadata):
    slug=metadata.get('_tuga_bank')
    return slug if slug in BANKS else None


def label(metadata):
    slug=bank(metadata)
    return BANKS[slug][0] if slug else None


def bind_speakers(voice):
    """Old profiles called their one real bank Default speaker;keep ID zero."""
    name=label(voice.metadata)
    if name:
        if set(voice.speakers)!={0}:raise ValueError('Verified Tuga profile must expose its single bank at speaker0')
        voice.speakers={0:name};voice.speaker_names=[name]


def offers(common):
    return [dict(common,id=FAMILY+'-'+slug,name='Tuga Kokoro '+name,style_name=slug+'.bin',
        style_url=url,style_sha256=sha,model_url=BASE+'/model.onnx',config_url=BASE+'/config.json',
        model_sha256=MODEL_SHA,model_config_sha256=CONFIG_SHA,model_revision=REVISION,
        speaker_name=name,model_card_url=BASE+'/README.md',
        model_card_sha256='f90d36e4f1f9033a3764fa52f40279969277228d1d517f3a5c0dcfb6241ffd35',
        source='Tuga Kokoro European Portuguese by logus2k;OpenVoiceOS Phoonnx export',
        license='Apache-2.0 model and Kokoro style banks;see downloaded MODEL-CARD.md and upstream attribution')
        for slug,(name,url,sha) in BANKS.items()]
