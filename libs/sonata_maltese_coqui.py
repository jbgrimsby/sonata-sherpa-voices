"""Approved fixed Maltese Coqui offer; no downloads or inference at import."""
import copy

IDENTITY='vits-coqui-mt-cv'
REVISION='ba279994006ecbd3aaa7988c3b100c6f17e3c426'
BASE='https://huggingface.co/csukuangfj/'+IDENTITY+'/resolve/'+REVISION+'/'
_SPEC={
 'profile':dict(id=IDENTITY,catalog_id=IDENTITY,catalog_engine='VITS',engine='vits',
   name='Maltese Coqui CV',display_language='Maltese (Malta)',language='mt_MT',
   languages=['mt','mt_MT'],quality='Full precision',model='model.onnx',tokens='tokens.txt',
   sample_rate=22050,speakers={'0':'Maltese CV'},default_speaker=0,
   model_revision=REVISION,components={'coqui_mt_cv':REVISION},
   source='NeonGecko Coqui Maltese Common Voice model; Sherpa ONNX export by csukuangfj. '
     'Export: https://huggingface.co/csukuangfj/'+IDENTITY+'/tree/'+REVISION+' ; '
     'original model: https://huggingface.co/neongeckocom/tts-vits-cv-mt/tree/9e4bd666169645cfa4c9206728813627e28630b3',
   license='Original NeonGecko model card and Coqui registry declare BSD-3-Clause. '
     'The Sherpa export has no separate LICENSE/model card; this declaration is not '
     'independent recording-rights clearance. Preserve applicable upstream notices. '
     'Voice Manager downloads the exact pinned upstream files; Sonata does not '
     'bundle or rehost weights and claims no speaker endorsement.',
   limitations='Maltese connected content checked with an independently calibrated recognizer; '
     'native pronunciation and naturalness have not been independently graded. '
     'Windows CPU delivery, character/digit preparation, cancellation and recovery '
     'tested in isolation, not live NVDA or audio hardware. Numeric safety spells '
     'digits individually when enabled; no Maltese cardinal/counting grammar. '
     'Disabling both Numbers and Digits leaves raw numerals, which this grapheme '
     'model may not speak. Verified single-letter names only; foreign c/y, '
     'digraph-unit and bare combining-mark review remain unqualified. No voice cloning.'),
 'files':{
  'model.onnx':dict(url=BASE+'model.onnx',size=71041784,sha256='b883b0d6f662ce50fcbbf7313c447c872f18f80d7ed5d2988243e59149624349'),
  'tokens.txt':dict(url=BASE+'tokens.txt',size=1732,sha256='0d849879f20ae6c639859584b101853457b1834e9f48a6011803d408b5642759'),
  'config.json':dict(url=BASE+'config.json',size=8456,sha256='c554b8a719426eed0599acd97840b653548d97c6ceae973e77313e7cdc984be8'),
  'language_ids.json':dict(url=BASE+'language_ids.json',size=15,sha256='7b6782a24dabf4221a6c74a0d2478ee66e255c4fe6cdfe643fb0b59238ab7c7d'),
  'speaker_ids.json':dict(url=BASE+'speaker_ids.json',size=19,sha256='53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f')}}

def definition():
    return copy.deepcopy(_SPEC)
