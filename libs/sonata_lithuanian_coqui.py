"""Pinned optional Lithuanian character-model contract;inert at import."""
import copy
from sonata_coqui_optional import _NOTICE
IDENTITY='vits-coqui-lt-cv'
REVISION='9479978f2889ca29fdada1b309a007f322ae63d6'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
   name='Lithuanian Coqui CV',display_language='Lithuanian (Lithuania)',language='lt_LT',
   languages=['lt','lt_LT'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
   sample_rate=22050,speakers={'0':'Lithuanian CV'},default_speaker=0,
   model_revision=REVISION,components={'coqui_lt_cv':REVISION},
   source='NeonGecko Coqui Lithuanian Common Voice model; Sherpa ONNX export by csukuangfj. '
     'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
     'original model: https://huggingface.co/neongeckocom/tts-vits-cv-lt/tree/5c7b52856cd144a3a852e43c272c54030c824b68',
   license=_NOTICE,limitations=(
     'Optional alternative Lithuanian voice. Available recognizers did not qualify '
     'on independent human Lithuanian controls; intelligibility and native '
     'pronunciation have not been independently graded. Ungraded matched '
     'recognition recovered connected Lithuanian content, not a calibrated '
     'content-quality score. Windows CPU delivery, short characters/numbers, '
     'cancellation and recovery were tested in isolation, not live NVDA or audio '
     'hardware. Other voices remain available; this is not the default. No voice '
     'cloning. For model pronunciation/content feedback, use the upstream model '
     'source pages below and include the selected voice and exact example text; '
     'report installation or delivery problems through Sonata support. No feedback '
     'or recordings are sent automatically.')),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71032571,sha256='91ae0e44fad586159d8460ec41a8e4d89f875ee7b4017fa2408d57413e685292'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1564,sha256='2024cdf48a7872c209573a35a81488187efbea2f3bcfbdd6f1f969fcf1f11438'),
  'config.json':dict(url=BASE+'config.json',size=8276,sha256='91e0d42706b3e199397e92bfa1b4d4597ff64f382e5c5f170411e559e12d22d6'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='5d036db6b7d4a5ab78f7133fb3c18a12de2333e2c5b3eaef716c163b1f34f7c0'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}}

def definition():return copy.deepcopy(_SPEC)
