"""Exact optional Dutch CSS10 source contract;no import-time I/O/inference."""
import copy
IDENTITY='vits-coqui-nl-css10'
REVISION='847030d2ded69665bd43bd7e49c552e5e726d24a'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_NOTICE=(
 'Original NeonGecko publisher current card declares BSD-3-Clause '
 '(f0cc92db6defbb81497e8b858cf527a48ce51d18),matching the Coqui registry. '
 'Reviewed export recipe binds unchanged trained snapshot '
 'be7a7c7bee463588626b10777d7fc14ed8c07a3e. Export has no separate model '
 'LICENSE/card. CSS10 Dutch dataset is declared CC0;CSS10 source repository '
 'is Apache-2.0. Source LibriVox recordings credit Bart de Leeuw and state '
 'public domain in the USA,with outside-USA verification caveat. Separate '
 'notices are not independent worldwide recording-rights clearance or speaker '
 'endorsement. Preserve applicable upstream notices. Voice Manager downloads '
 'pinned publisher files;Sonata does not bundle or rehost model weights.')
_LIMIT=(
 'Optional Dutch alternative,not a replacement or default. Connected Dutch '
 'content passed calibrated recognition;native pronunciation/prosody have not '
 'been independently graded. This exact model needs the model-specific letter '
 'name workaround for a/e/i/o/u/q. Use NVDA spelling functionality for explicit '
 'letter speech. When First Letter names is enabled,a compatible First Dutch '
 'spelling update is also required;older First may leave uppercase vowels and '
 'q/Q weak. Ordinary Dutch and other voice choices are unchanged. Isolated '
 'Windows CPU/helper and Manager checks are not live NVDA/device acceptance. '
 'No voice cloning. Use the upstream source pages with exact example text '
 'for pronunciation feedback;report install/delivery issues through Sonata '
 'support. No feedback or recordings are sent automatically.')
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
  name='Dutch Coqui CSS10',display_language='Dutch (Netherlands)',language='nl_NL',
  languages=['nl','nl_NL'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
  sample_rate=22050,speakers={'0':'Dutch CSS10'},default_speaker=0,
  model_revision=REVISION,components={'coqui_nl_css10':REVISION},
  source='NeonGecko Coqui Dutch CSS10;Sherpa ONNX export by csukuangfj. '
   'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
   'current publisher notice: https://huggingface.co/neongeckocom/tts-vits-css10-nl/tree/f0cc92db6defbb81497e8b858cf527a48ce51d18 ; '
   'reviewed export recipe: https://huggingface.co/csukuangfj/vits-coqui-fi-css10/blob/7cee8cc8cb7605de7268e4893613964740348985/vits-coqui.sh',
  license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71024118,sha256='9f059842bdac4c31db63523ebc686ad565daf859dead250d7de7637f186dbf6e'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1410,sha256='4b4ba3385bf661b87735835de24365e25623d250be0621bc184dff050df4c2fb'),
  'config.json':dict(url=BASE+'config.json',size=7915,sha256='936357a6d27eee6a08f87ced2b388bcf735a7201f647728dd23b8b96ff3b6acd'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='c79383f40940714f402bfe5f402182be77efd29a15fe3865ff4380fabed50078'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=17,sha256='eac66db8ed8b0e9c5a697923b0aa2cc42110dee86ab2c30fdbf8c71e8de67f9b')}}

def definition():return copy.deepcopy(_SPEC)
