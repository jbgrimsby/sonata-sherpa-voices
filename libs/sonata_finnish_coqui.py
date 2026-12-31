"""Exact optional Finnish CSS10 data;no import-time network or inference."""
import copy
IDENTITY='vits-coqui-fi-css10'
REVISION='878d1d793353d8fe640a177ea56d3189373110a6'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_NOTICE=(
    'Original NeonGecko publisher current model card declares BSD-3-Clause '
    '(60eda10372abb83f4b492d1fe24c80a4e2ab6e12);this is a README-only correction '
    'for unchanged weights from 528484f557830291d300ed23246621ed3c5f6e8d and '
    'agrees with the Coqui registry. The reviewed Sherpa export recipe binds '
    'that same source. The export has no separate model LICENSE/card. CSS10 '
    'Finnish dataset is declared CC0;CSS10 source repository is Apache-2.0. '
    'Source LibriVox recordings credit Harri Tapani Ylilammi and state public '
    'domain in the USA,with outside-USA verification caveat. These separate '
    'notices are not independent worldwide recording-rights clearance or '
    'speaker endorsement. Preserve applicable upstream notices. Voice Manager '
    'downloads exact pinned publisher files;Sonata does not bundle or rehost weights.')
_LIMIT=(
    'Optional Finnish alternative,not a replacement or default. Native Finnish '
    'pronunciation and prosody have not been independently graded. Some isolated '
    'vowels are quieter than connected speech. Actual Windows CPU delivery, '
    'characters,numbers,cancellation and recovery were checked in isolation, '
    'not live NVDA or audio hardware. No voice cloning. For pronunciation '
    'feedback use the upstream model source pages with exact example text; '
    'report install/delivery problems through Sonata support. No feedback '
    'or recordings are sent automatically.')
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
   name='Finnish Coqui CSS10',display_language='Finnish (Finland)',language='fi_FI',
   languages=['fi','fi_FI'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
   sample_rate=22050,speakers={'0':'Finnish CSS10'},default_speaker=0,
   model_revision=REVISION,components={'coqui_fi_css10':REVISION},
   source='NeonGecko Coqui Finnish CSS10;Sherpa ONNX export by csukuangfj. '
     'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
     'publisher current notice: https://huggingface.co/neongeckocom/tts-vits-css10-fi/tree/60eda10372abb83f4b492d1fe24c80a4e2ab6e12 ; '
     'reviewed export recipe: https://huggingface.co/csukuangfj/'+IDENTITY+'/blob/7cee8cc8cb7605de7268e4893613964740348985/vits-coqui.sh',
   license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71024120,sha256='2e4f8843ce5fd4836e19b204579ba4dd89b6e4d03c16f6a5cd3c69faed5873a3'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1410,sha256='4b4ba3385bf661b87735835de24365e25623d250be0621bc184dff050df4c2fb'),
  'config.json':dict(url=BASE+'config.json',size=8067,sha256='58286a00db54a784377b5b6e205536bf63b1519cc79e044604ea0ab99af49f71'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='f83a06131fbf86e1ac780a4d50a11ae0e3ead68fb5041a433157de63192eeaff'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=18,sha256='848afa94073413e2bc6046a57d98f3f98bce7f109b1388fb540713474bbe2d6b')}}

def definition():return copy.deepcopy(_SPEC)
