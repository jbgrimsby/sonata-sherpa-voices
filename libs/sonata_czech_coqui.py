"""Pinned optional Czech Coqui;no network/inference at import."""
import copy
from sonata_coqui_optional import _NOTICE,_LIMIT
IDENTITY='vits-coqui-cs-cv'
REVISION='81d4e59d374abe621e33e96cdd7e79ffd92f7860'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
   name='Czech Coqui CV',display_language='Czech (Czechia)',language='cs_CZ',
   languages=['cs','cs_CZ'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
   sample_rate=22050,speakers={'0':'Czech CV'},default_speaker=0,
   model_revision=REVISION,components={'coqui_cs_cv':REVISION},
   source='NeonGecko Coqui Czech Common Voice model; Sherpa ONNX export by csukuangfj. '
     'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
     'original model: https://huggingface.co/neongeckocom/tts-vits-cv-cs/tree/5e7c4c5ddf06d90f90b24b6c33035a1019869642',
   license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71037174,sha256='980b1b73ea041547963b1276eb17ecf90ec4be7ee2e5f636a9f673b031ec3c3f'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1648,sha256='9239aa79c37ff7d65a005dfecbfceab93e05189ce19bec0d7f5c6de67a1e4e62'),
  'config.json':dict(url=BASE+'config.json',size=8519,sha256='94bc196527d1f7f192f05b9788745ad9e09047dbd3abb14ea1d77d3efabbeabf'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='981813d6dd57a2a0cc40771197b6dd54add95a87ee08b47c2a983b56e4be309d'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}}

def definition():return copy.deepcopy(_SPEC)
