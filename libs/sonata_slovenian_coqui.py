"""Approved optional Slovenian Coqui contract; no inference at import."""
import copy
from sonata_coqui_optional import _NOTICE,_LIMIT

IDENTITY='vits-coqui-sl-cv'
REVISION='128e154cd95db3f3f0138d341fd028dd912e9e98'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
   name='Slovenian Coqui CV',display_language='Slovenian (Slovenia)',language='sl_SI',
   languages=['sl','sl_SI'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
   sample_rate=22050,speakers={'0':'Slovenian CV'},default_speaker=0,
   model_revision=REVISION,components={'coqui_sl_cv':REVISION},
   source='NeonGecko Coqui Slovenian Common Voice model; Sherpa ONNX export by csukuangfj. '
     'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
     'original model: https://huggingface.co/neongeckocom/tts-vits-cv-sl/tree/06d23d84fa3a982a9a109a2ca8bf48cbcc60fe72',
   license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71026426,sha256='308009ef5b939ed73d4e1b70c607761a5fd648cfb420325ce6832750f50efcc7'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1452,sha256='19ba6af07ba70f48b39af7b343ab9302c1b67f0b88b51214023302fa920e07f8'),
  'config.json':dict(url=BASE+'config.json',size=8039,sha256='96701091cf628e6e315fa754af34d8c02f1328a4cfd01a544312bd2df58caa78'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='a442bfb6dd121b7f8f0f9864b841cbe7314ea8108643741a7dce19ec03d09860'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}}

def definition():return copy.deepcopy(_SPEC)
