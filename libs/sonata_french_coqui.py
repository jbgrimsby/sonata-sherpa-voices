"""Exact optional French CSS10 contract;no import-time I/O or inference."""
import copy
IDENTITY='vits-coqui-fr-css10'
REVISION='28c4a51774c8c0dcf8e0dc0571097be7cb161893'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_NOTICE=(
 'Original NeonGecko publisher model card declares BSD-3-Clause '
 '(a3247f154d2fa5099bee23de35ba19907bc31b48),matching the Coqui registry. '
 'The reviewed Sherpa conversion recipe binds that same original snapshot. '
 'Export has no separate model LICENSE/card. CSS10 French dataset is declared '
 'CC0;CSS10 source repository is Apache-2.0. Source LibriVox recordings credit '
 'Gilles G. Le Blanc and state public domain in the USA,with outside-USA '
 'verification caveat. These separate notices are not independent worldwide '
 'recording-rights clearance or speaker endorsement. Preserve applicable '
 'upstream notices. Voice Manager downloads exact pinned publisher files;'
 'Sonata does not bundle or rehost model weights.')
_LIMIT=(
 'Optional French alternative,not a replacement or default. Connected French '
 'was recognizable in calibrated automated checks,but one final word was '
 'missed or misspelled in the matched transcripts. That is not proof of a '
 'transport cutoff or perfect content. Native pronunciation and prosody have '
 'not been independently graded. Short words,letter names,numbers,cancellation '
 'and recovery were checked with the selected Windows CPU helper in isolation;'
 'not live NVDA or audio-hardware acceptance. No voice cloning. For pronunciation '
 'feedback use the upstream model source pages with exact example text;report '
 'install/delivery problems through Sonata support. No feedback or recordings '
 'are sent automatically.')
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
  name='French Coqui CSS10',display_language='French (France)',language='fr_FR',
  languages=['fr','fr_FR'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
  sample_rate=22050,speakers={'0':'French CSS10'},default_speaker=0,
  model_revision=REVISION,components={'coqui_fr_css10':REVISION},
  source='NeonGecko Coqui French CSS10;Sherpa ONNX export by csukuangfj. '
   'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
   'original publisher: https://huggingface.co/neongeckocom/tts-vits-css10-fr/tree/a3247f154d2fa5099bee23de35ba19907bc31b48 ; '
   'reviewed conversion recipe: https://huggingface.co/csukuangfj/vits-coqui-fi-css10/blob/7cee8cc8cb7605de7268e4893613964740348985/vits-coqui.sh ; '
   'CSS10: https://github.com/Kyubyong/css10/tree/b13551d643fb11b54e037284c23a2eb0f92c5dc0',
  license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71024119,sha256='5638372974d5293c83ccef2fe1a758499a1ba012f7954bd1f3792331ae620227'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1410,sha256='4b4ba3385bf661b87735835de24365e25623d250be0621bc184dff050df4c2fb'),
  'config.json':dict(url=BASE+'config.json',size=7870,sha256='eeb2574804eea6d31cd4a695702c8946775ce2564a3a27d38798f32e99443e50'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='34b618c6f74409c840996348eabc49ec3d62bcdcc1e5e969b9e5596c40705e0a'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='d761c92b62596a64955ae17af483579711b2cebecc965c8304a5cac64eefc620')}}


def definition():return copy.deepcopy(_SPEC)
