"""Pinned optional Bulgarian Coqui;no download or inference at import."""
import copy
from sonata_coqui_optional import _NOTICE,_LIMIT
IDENTITY='vits-coqui-bg-cv'
REVISION='3b6d13d6eefa9b8f5d6a8fc7008f9d8551d2317a'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
   name='Bulgarian Coqui CV',display_language='Bulgarian (Bulgaria)',language='bg_BG',
   languages=['bg','bg_BG'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
   sample_rate=22050,speakers={'0':'Bulgarian CV'},default_speaker=0,
   model_revision=REVISION,components={'coqui_bg_cv':REVISION},
   source='NeonGecko Coqui Bulgarian Common Voice model; Sherpa ONNX export by csukuangfj. '
     'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
     'original model: https://huggingface.co/neongeckocom/tts-vits-cv-bg/tree/cb15b38ac4131e2061b171743366bd0864ae5dee',
   license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71024122,sha256='0470968febca79c05fa6bce5edacb813476c7bdd8196b91cdcf935b41cd1c303'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1410,sha256='4b4ba3385bf661b87735835de24365e25623d250be0621bc184dff050df4c2fb'),
  'config.json':dict(url=BASE+'config.json',size=8552,sha256='314810d500b96dcc57f4fb3252707615b10270947c2c1721b0df7e5448cce49a'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='357a9384e70539f8c56736f1a60d72d3b184abaa88849b7baf76d47a99c53194'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}}
def definition():return copy.deepcopy(_SPEC)
