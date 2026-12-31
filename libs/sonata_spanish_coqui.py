"""Exact optional Spanish CSS10 contract;no import-time I/O or inference."""
import copy
IDENTITY='vits-coqui-es-css10'
REVISION='2e424ef1e144e14852cd8e4c42ce237f225e709d'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_NOTICE=(
 'Original NeonGecko publisher model card declares BSD-3-Clause at '
 '6477ababf77c3102cf1fbbc3092810c290634085,matching the Coqui registry. '
 'The reviewed Sherpa conversion recipe binds original snapshot '
 '098d86d7755ae33ce745743b97f7d0d7e4b271cd;the corrected notice changes '
 'no original weights. Export has no separate model LICENSE/card. CSS10 '
 'Spanish dataset is declared CC0;CSS10 source repository is Apache-2.0. '
 'CSS10 attributes LibriVox recordings Bailen,El 19 de Marzo y el 2 de Mayo '
 'and La Batalla de los Arapiles to reader Tux. These separate notices are '
 'not independent worldwide recording-rights clearance or speaker endorsement. '
 'Preserve applicable upstream notices. Voice Manager downloads exact pinned '
 'publisher files;Sonata does not bundle or rehost model weights.')
_LIMIT=(
 'Optional Spanish alternative,not a replacement or default. Connected '
 'Spanish content was recognizable in calibrated automated checks,with minor '
 'transcription discrepancies;native pronunciation and prosody have not been '
 'independently graded. Short labels,numbers,index/completion,cancellation and '
 'recovery were checked with the selected Windows CPU helper in isolation,not '
 'live NVDA or audio-hardware acceptance. Use NVDA spelling functionality for '
 'individual letters. This exact model uses the verified name i latina for '
 'explicit i/I;First Letter names requires the matching First update '
 '(3a75fe0c or later including that change). Without spelling functionality '
 'the isolated raw i may remain nearly silent. Observable custom readings and '
 'silence are honored against native spelling;unchanged identity/restoring '
 'rules cannot be distinguished from no-match at Sonata and receive the '
 'verified name. Original capital commands are retained,but audible capital '
 'pitch modulation was not established. No voice cloning. For pronunciation '
 'feedback use the upstream model source pages with exact example text;report '
 'install/delivery problems through Sonata support. No feedback or recordings '
 'are sent automatically.')
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
  name='Spanish Coqui CSS10',display_language='Spanish (Spain)',language='es_ES',
  languages=['es','es_ES'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
  sample_rate=22050,speakers={'0':'Tux'},default_speaker=0,
  model_revision=REVISION,components={'coqui_es_css10':REVISION},
  source='NeonGecko Coqui Spanish CSS10;Sherpa ONNX export by csukuangfj. '
   'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
   'publisher notice: https://huggingface.co/neongeckocom/tts-vits-css10-es/tree/6477ababf77c3102cf1fbbc3092810c290634085 ; '
   'original snapshot: https://huggingface.co/neongeckocom/tts-vits-css10-es/tree/098d86d7755ae33ce745743b97f7d0d7e4b271cd ; '
   'reviewed conversion recipe: https://huggingface.co/csukuangfj/vits-coqui-fi-css10/blob/7cee8cc8cb7605de7268e4893613964740348985/vits-coqui.sh ; '
   'CSS10: https://github.com/Kyubyong/css10/tree/b13551d643fb11b54e037284c23a2eb0f92c5dc0 ; '
   'dataset: https://www.kaggle.com/datasets/bryanpark/spanish-single-speaker-speech-dataset',
  license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71024120,sha256='96ca6d85e11556e0d0bf28b6f9260af6b3b0c6255bbb42abfb836c567358ead0'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1410,sha256='4b4ba3385bf661b87735835de24365e25623d250be0621bc184dff050df4c2fb'),
  'config.json':dict(url=BASE+'config.json',size=7885,sha256='a90edf31bab2d572bf24077bed047eeab99291ab4cb4ca9202acded8cf67c61d'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='6559bd612eb793fe99366ca28721a6f9360448baf396043a0306e41f2e79d200'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=16,sha256='7f5e31dbdbd1141318bf3d321284f17ecf386908eab58ce449a7e0591d6e5453')}}

def definition():return copy.deepcopy(_SPEC)
