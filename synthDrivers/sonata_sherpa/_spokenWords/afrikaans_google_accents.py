"""Finite sourced whole-letter spelling on the checked Afrikaans Google graph.

The two-scalar alias is only the complete e+diaeresis received together.
Never infer its absent e from an isolated mark or rewrite ordinary words.
"""
IDENTITY='vits-piper-af_ZA-google-medium'
REVISION='piper-613b6e5ad36ddca4e70e171957291483dc244d9f-native-v1'
MODEL_SHA256='ba17e4a57f2f4a9da5947bc0066c461d2684a36d4085faf63c434ae8ce8ff795'
CONFIG_SHA256='afa86761f3c6738bea27e20fa8174df0ce1f021b5a8d3504d9358880b1f53155'
NAMES={'ë':'e met ’n deelteken','ê':'e met ’n kappie','e\u0308':'e met ’n deelteken'}


def selected(metadata,language):
    return(isinstance(metadata,dict)and metadata.get('catalog_id')==IDENTITY
        and metadata.get('model_revision')==REVISION and metadata.get('engine')=='phoonnx'
        and metadata.get('pipeline')=='piper_native'and metadata.get('phoneme_type')=='espeak'
        and metadata.get('model_sha256')==MODEL_SHA256
        and metadata.get('model_config_sha256')==CONFIG_SHA256
        and metadata.get('sample_rate')==22050 and language in('af','af_ZA','af-ZA'))


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    return [(raw,NAMES[raw],'bundled_afrikaans_google_explicit_letter_description')
            if words is None and raw in NAMES else(raw,words,kind)
            for raw,words,kind in packet]
