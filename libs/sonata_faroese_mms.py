"""Qualified optional Faroese MMS;immutable publisher files,no download at import."""
import copy
IDENTITY='vits-mms-fao-willwade'
REVISION='e0f0e278ec7270b7c9b7f621cdde82d6b46528ce'
BASE='https://huggingface.co/willwade/mms-tts-multilingual-models-onnx/resolve/'+REVISION+'/fao/'
_SPEC={'profile':{
    'id':IDENTITY,'catalog_id':IDENTITY,'catalog_engine':'VITS','engine':'vits',
    'name':'Faroese MMS','display_language':'Faroese','language':'fo','languages':['fo','fo_Latn'],
    'quality':'Full precision','model':'model.onnx','tokens':'tokens.txt','sample_rate':16000,
    'speakers':{'0':'Faroese MMS'},'default_speaker':0,'model_revision':REVISION,
    'components':{'faroese_mms':REVISION,'faroese_standalone_digits':1},
    'source':'Meta MMS Faroese model;independent ONNX conversion by willwade. '
        'https://huggingface.co/facebook/mms-tts-fao ; '
        'https://huggingface.co/willwade/mms-tts-multilingual-models-onnx/tree/'+REVISION+'/fao . '
        'Pinned original conversion before malformed timing-output patch;not Meta endorsement.',
    'license':'Publisher model CC-BY-NC-4.0 (noncommercial): '
        'https://creativecommons.org/licenses/by-nc/4.0/ . Attribute Meta MMS and converter willwade. '
        'Converter code MIT does not relicense model weights. Sonata downloads publisher assets '
        'directly,does not bundle/rehost weights or claim wider recording/training rights clearance.',
    'limitations':'Native Faroese pronunciation/intelligibility not independently graded. '
        'Windows CPU delivery,spelling,cancellation/recovery and private Manager lifecycle tested,not live NVDA. '
        'The model uses characters;embedded language is unknown,explicit Faroese identity derives from publisher fao. '
        'Exact standalone ASCII digits0–9 have sourced neutral word delivery in ordinary/explicit character modes. '
        'No productive Faroese number grammar:multi-digit strings,IDs,signs,decimals and digits inside prose are not '
        'expanded by this finite workaround and unsupported raw characters may be omitted. Use authored words for '
        'those contexts. No fo-FO alias. Observable native custom/identity/silence remain;unchanged stock dictionary '
        'matches cannot be distinguished from raw input without existing bound metadata,no dictionary rerun. '
        'One prior post-cancel recovery onset1230ms is distinct from warm latency. No voice cloning.'},
    'files':{
        'model.onnx':{'url':BASE+'model.onnx','size':114016184,'sha256':'f1a8cb6a6666829cf47c195aa2d9dd918f9053a49014eb7a4bef8823c651e860'},
        'tokens.txt':{'url':BASE+'tokens.txt','size':334,'sha256':'c8dc90a2b1a238822c600dabdd3a8dfc3ca87a0e9dfee3caa05152ce668773a0'}}}

def definition():return copy.deepcopy(_SPEC)
