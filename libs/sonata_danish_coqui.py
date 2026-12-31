"""Exact optional Danish CV contract;no import-time I/O or inference."""
import copy

IDENTITY='vits-coqui-da-cv'
REVISION='c8d05eb4394660d40d7955fa2cee9d025950aa6e'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_NOTICE=(
 'Original NeonGecko publisher card declares BSD-3-Clause '
 '(a822eead8afcc5c3a096df96edcbbcf94f25b936),matching the Coqui registry. '
 'The reviewed official Sherpa data archive matches all five pinned standalone '
 'export files. Export has no separate model LICENSE/card. These publisher '
 'notices are not independent recording-rights clearance or speaker consent. '
 'Preserve applicable upstream notices. Voice Manager downloads exact pinned '
 'publisher files;Sonata does not bundle or rehost model weights.')
_LIMIT=(
 'Optional Danish alternative,not a replacement or default. Connected Danish '
 'was recovered in diagnostic recognition,but the available recognizer did not '
 'qualify on the independent human controls;content intelligibility and native '
 'pronunciation remain independently ungraded. Nine near-silent vowel names '
 'use a narrowly qualified native eSpeak fallback in explicit singleton spelling '
 'only. Use NVDA spelling functionality;First Letter names needs the matching '
 'First update. A uses the same installed engine\'s request-local /æ/ vowel '
 'primitive,not its English alphabet name;A and Æ stay distinct. Stød and full '
 'native prosody are not certified. Observable changed dictionary labels and '
 'silence are preserved;stock NVDA cannot reveal unchanged or restoring matches, '
 'which also receive the verified name on this exact spelling path. Ordinary '
 'text and Braille are unchanged. Actual Windows CPU/helper and private Manager '
 'checks are isolated,not live NVDA or audio-hardware acceptance. No voice cloning. '
 'Report pronunciation feedback with exact example text to the upstream model '
 'source;report install/delivery issues through Sonata support. No feedback or '
 'recordings are sent automatically.')
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
  name='Danish Coqui CV',display_language='Danish (Denmark)',language='da_DK',
  languages=['da','da_DK'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
  sample_rate=22050,speakers={'0':'Danish CV'},default_speaker=0,
  model_revision=REVISION,components={'coqui_da_cv':REVISION},
  source='NeonGecko Coqui Danish CV;Sherpa ONNX export by csukuangfj. '
   'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
   'original publisher: https://huggingface.co/neongeckocom/tts-vits-cv-da/tree/a822eead8afcc5c3a096df96edcbbcf94f25b936 ; '
   'Coqui registry: https://github.com/coqui-ai/TTS/blob/dev/TTS/.models.json',
  license=_NOTICE,limitations=_LIMIT),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71042551,sha256='f8f27b8bcee728b0d103b943afed72329119b408b0d5152234c145e4ad7c1d92'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1746,sha256='a371f07eebe7d595d5dd631c54a37425cc9cf2d65d0f2d56de5186dae354f7bb'),
  'config.json':dict(url=BASE+'config.json',size=8437,sha256='4dd84c42ba9c918d47c6ce5005f622a2bf264beaa19cab4c271608fd6885677d'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='74f98da07bd8fc70060157ba2a69ae32c45089c4fa63e64a43227d5f48ca27d8'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}}


def definition():return copy.deepcopy(_SPEC)
