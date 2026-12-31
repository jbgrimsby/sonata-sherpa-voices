"""Two sourced Gujarati spelling components on the checked Google voice.

Only unresolved explicit packets are repaired. A dotted unresolved cluster
may expose its verified sign while retaining every unknown neighbour;this
does not invent a dotted-circle/vowel name or rewrite ordinary Gujarati.
"""
IDENTITY='vits-piper-gu_IN-google-medium'
REVISION='piper-613b6e5ad36ddca4e70e171957291483dc244d9f-native-v1'
MODEL_SHA256='3286099de6e8850145f4a0fc8e4b294b7f3120af77e756e4fa71b4329bbb04d7'
CONFIG_SHA256='056138f67848530afde5aa781c5a8df655574a1d86710b380cfe62f81ebd3de2'
NAMES={'ં':'અનુસ્વાર','ઃ':'વિસર્ગ'}


def selected(metadata,language):
    return(isinstance(metadata,dict)and metadata.get('catalog_id')==IDENTITY
        and metadata.get('model_revision')==REVISION and metadata.get('engine')=='phoonnx'
        and metadata.get('pipeline')=='piper_native'and metadata.get('phoneme_type')=='espeak'
        and metadata.get('model_sha256')==MODEL_SHA256
        and metadata.get('model_config_sha256')==CONFIG_SHA256
        and metadata.get('sample_rate')==22050 and language in('gu','gu_IN','gu-IN'))


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    result=[]
    for raw,words,kind in packet:
        if words is None and isinstance(raw,str)and any(ch in NAMES for ch in raw):
            for ch in raw:
                result.append((ch,NAMES[ch],'bundled_gujarati_google_explicit_sign_name')
                    if ch in NAMES else(ch,None,'unresolved'))
        else:result.append((raw,words,kind))
    return result
