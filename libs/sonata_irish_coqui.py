"""Approved, pinned Irish Sherpa/Coqui offer; no runtime or download at import."""
import copy

REVISION='63fbec4e045cdb13098d6f8be0b078d0f907a8b4'
BASE='https://huggingface.co/csukuangfj/vits-coqui-ga-cv/resolve/'+REVISION+'/'
IDENTITY='vits-coqui-ga-cv'
_SPEC={
 'profile':{
  'id':IDENTITY,'catalog_id':IDENTITY,'catalog_engine':'VITS','engine':'vits',
  'name':'Irish Coqui CV','display_language':'Irish (Ireland)','language':'ga_IE',
  'languages':['ga','ga_IE'],'quality':'Full precision','model':'model.onnx','tokens':'tokens.txt',
  'sample_rate':22050,'speakers':{'0':'Irish CV'},'default_speaker':0,
  'model_revision':REVISION,'components':{'irish_coqui':REVISION},
  'source':'NeonGecko Coqui Irish Common Voice model; Sherpa ONNX export by csukuangfj. '
    'https://huggingface.co/csukuangfj/vits-coqui-ga-cv/tree/'+REVISION+' ; '
    'original https://huggingface.co/neongeckocom/tts-vits-cv-ga/tree/178a25580efa4fbc8c35143aa7a5cbf441732321',
  'license':'Original NeonGecko model card and Coqui registry declare BSD-3-Clause. '
    'The Sherpa export has no separate LICENSE/model card; the declaration is not '
    'independent recording-rights clearance. Preserve applicable upstream notices. '
    'Voice Manager downloads the exact original publisher/export files; Sonata does '
    'not bundle or rehost weights and claims no speaker endorsement.',
  'limitations':'Irish intelligibility not independently graded; no suitable calibrated ASR. '
    'Windows CPU delivery, cancellation and recovery tested in isolation, not live NVDA '
    'or native pronunciation approval. Abstract numbers 0–99 and standalone 100–999; '
    'other numeric contexts use existing digit fallback when enabled. Both Numbers '
    'and Digits disabled leaves raw numerals, which this grapheme model may not speak. '
    'Bare combining-accent review remains separate; no voice cloning.'},
 'files':{
  'model.onnx':{'url':BASE+'model.onnx','size':71024118,'sha256':'71892012cf9e7f15a6dd6ef304d199ec00c1200fb4cbda5cff2fb2e83652f4ea'},
  'tokens.txt':{'url':BASE+'tokens.txt','size':1410,'sha256':'4b4ba3385bf661b87735835de24365e25623d250be0621bc184dff050df4c2fb'},
  'config.json':{'url':BASE+'config.json','size':7994,'sha256':'a2f975ed83fb61532670af3c8e83a562b5f5d4a10799a073b7863f6617913a04'},
  'language_ids.json':{'url':BASE+'language_ids.json','size':15,'sha256':'428be31addeacc60bd6cb7f8f4dbe9e9bf6f2c372be6b108f997d876eaebe66a'},
  'speaker_ids.json':{'url':BASE+'speaker_ids.json','size':19,'sha256':'53fabaf6d3be6fd2e9640da089ff39556eb100a6b392a4f49900ca29d7cd434f'}}}

def definition():
    return copy.deepcopy(_SPEC)
