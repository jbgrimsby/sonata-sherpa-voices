"""Approved standalone Slovak Coqui contract,not an application archive."""
import copy
from sonata_coqui_optional import _NOTICE,_LIMIT
IDENTITY='vits-coqui-sk-cv'
REVISION='baff062cc144f737ef3c886ec5385744a756257f'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
   name='Slovak Coqui CV',display_language='Slovak (Slovakia)',language='sk_SK',
   languages=['sk','sk_SK'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
   sample_rate=22050,speakers={'0':'Slovak CV'},default_speaker=0,
   model_revision=REVISION,components={'coqui_sk_cv':REVISION},
   source='NeonGecko Coqui Slovak Common Voice model; standalone Sherpa ONNX export by csukuangfj. '
     'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
     'original model: https://huggingface.co/neongeckocom/tts-vits-cv-sk/tree/339546c562106429f3e7ef827080577c148ef51c',
   license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71039479,sha256='e76880e89b9b72ced402276a8a7e850bee283a56364037b87dd4ef1ccc0a1b7b'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1690,sha256='55f4accf00db2b77567989dc9bdb5a01300502c6246eafaf5534e6b350fcce58'),
  'config.json':dict(url=BASE+'config.json',size=8434,sha256='be07407df5ab8d279619208662eb3c71c373b7e5d77ea635513078b883c583f5'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='2e4c813b85aa5ce4937c2c94546e333a669bc91520a7ec0c372708940da670fa'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}}
def definition():return copy.deepcopy(_SPEC)
