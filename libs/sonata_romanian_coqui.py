"""Approved optional Romanian Coqui files; no inference/download at import."""
import copy
from sonata_coqui_optional import _NOTICE,_LIMIT
IDENTITY='vits-coqui-ro-cv'
REVISION='af648d974de36d3df5b27f02211226263bdd2579'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
   name='Romanian Coqui CV',display_language='Romanian (Romania)',language='ro_RO',
   languages=['ro','ro_RO'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
   sample_rate=22050,speakers={'0':'Romanian CV'},default_speaker=0,
   model_revision=REVISION,components={'coqui_ro_cv':REVISION},
   source='NeonGecko Coqui Romanian Common Voice model; Sherpa ONNX export by csukuangfj. '
     'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
     'original model: https://huggingface.co/neongeckocom/tts-vits-cv-ro/tree/b1f125a250cd74ccddab195817a2b8d977ed53cf',
   license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71027961,sha256='0b8082a16db60dff0a18d1c30ca0c66356e951e1b2c5204d5af4105467a98292'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1480,sha256='3dd5ead1385fe4bd5b01a4d34e7ee5083026ddd874dd1a94e70e5477f2c6d2f6'),
  'config.json':dict(url=BASE+'config.json',size=8324,sha256='764ff8db05d7b0e6765ee91829d09f09be3c75149c5e06b68bef5ec344379f17'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='5af45aeee09e671b66603c9238a5490075df1771be082704b2cac8aa6f3dcb9c'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}}
def definition():return copy.deepcopy(_SPEC)
