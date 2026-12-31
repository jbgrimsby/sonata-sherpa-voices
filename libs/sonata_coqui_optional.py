"""Jim-approved optional Swedish/Croatian Coqui offers; fixed upstream bytes."""
import copy

_NOTICE=(
    'Original NeonGecko model card declares BSD-3-Clause. The Sherpa export has '
    'no separate LICENSE/model card; this declaration is not independent '
    'recording-rights clearance. Preserve applicable upstream notices. '
    'Voice Manager downloads the exact pinned upstream files; Sonata does not '
    'bundle or rehost model weights or claim speaker endorsement.')
_LIMIT=(
    'Optional alternative voice with known content-quality concerns. Calibrated '
    'automated recognition recovered connected speech less reliably than the '
    'reference recordings; native pronunciation and intelligibility have not '
    'been independently graded. Windows CPU delivery, short characters/numbers, '
    'cancellation and recovery were tested in isolation, not live NVDA or audio '
    'hardware. Other voices remain available; this is not the default. No voice '
    'cloning. For model pronunciation/content feedback, use the upstream model '
    'source pages below and include the selected voice and exact example text; '
    'report installation or delivery problems through Sonata support. No '
    'feedback or recordings are sent automatically.')

_ROWS={
 'sv':dict(revision='e1c955a9e04908d250d0b618fb336a2bb82f2b1e',original='16b05312ed40a891e1d6805f754b7a30c134031d',name='Swedish',language='sv_SE',display='Swedish (Sweden)',
   files={
    'model.onnx':(71030264,'58fea45d305c756c0f678f5fbc62826e6ad119dde53a32e3b382a28c557c6522'),
    'tokens.txt':(1522,'935c3204040f87b44e302bcb572aee57c67666f1d3c7fff639615f187e6195da'),
    'config.json':(8378,'864eaed1634109cd262cf60cdff92a9fac457679797b962bbceeae0030753d2c'),
    'language_ids.json':(15,'92963a4551ca8a48a29566be1191e91e70fa2d83246baea14008e8628202efa8'),
    'speaker_ids.json':(19,'53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}),
 'hr':dict(revision='35e858fc1fa52e118cf5982747be71d7d92a6042',original='7ba17c08ccf1b86f6730e7bd155994ae9b259ee5',name='Croatian',language='hr_HR',display='Croatian (Croatia)',
   files={
    'model.onnx':(71043321,'da0c73f01aea70552aa4c09ec5f45106280fc913f16280ad989b545cf3a68cd9'),
    'tokens.txt':(1760,'951a6adf017defcf32c9612e84e43a46a0561c9513b01faadec50e5054ac436b'),
    'config.json':(8452,'484ca1da303fd91818573b2406c5e0bbac795d226031dbee65cd3a4c20e37ab8'),
    'language_ids.json':(15,'c8900173946f87b2a49a5c9f7d81598eec9465cbe2e0a08e32c9f3cab715cd81'),
    'speaker_ids.json':(19,'53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')})}

IDENTITIES=tuple('vits-coqui-'+code+'-cv'for code in _ROWS)

def definition(identity):
    """A fresh fixed contract, never caller-supplied assets or remote code."""
    if identity not in IDENTITIES:raise ValueError('Unknown optional Coqui voice')
    code=identity.split('-')[2];r=_ROWS[code];revision=r['revision']
    base='https://huggingface.co/csukuangfj/'+identity+'/resolve/'+revision+'/'
    profile=dict(id=identity,catalog_id=identity,catalog_engine='VITS',engine='vits',
      name=r['name']+' Coqui CV',display_language=r['display'],language=r['language'],
      languages=[code,r['language']],quality='Full precision',model='model.onnx',
      tokens='tokens.txt',sample_rate=22050,speakers={'0':r['name']+' CV'},
      default_speaker=0,model_revision=revision,components={'coqui_'+code+'_cv':revision},
      source='NeonGecko Coqui '+r['name']+' Common Voice model; Sherpa ONNX export by csukuangfj. '
        'Export: https://huggingface.co/csukuangfj/'+identity+'/tree/'+revision+' ; '
        'original model: https://huggingface.co/neongeckocom/tts-vits-cv-'+code+'/tree/'+r['original'],
      license=_NOTICE,limitations=_LIMIT)
    return copy.deepcopy(dict(profile=profile,files={n:dict(url=base+n,size=size,sha256=h)for n,(size,h)in r['files'].items()}))
