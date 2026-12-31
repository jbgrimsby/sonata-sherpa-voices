"""Exact received above-hamza component on the checked Urdu Aegis graph.

Navees author's native technical descriptor,not an invented school name.
No U0621/U06C2 alias,normalization,ordinary reading or missing-parent rule.
"""
IDENTITY='vits-piper-ur_PK-aegis_female-medium'
REVISION='piper-5041a7a49ae5b3a0f30e6837769eb03fdbb231bd-raw-v1'
MODEL_SHA256='3ec306035cfd0bbc22342fee5890450708a16dd231809522731678aa583c961f'
CONFIG_SHA256='a8385c217a7e276acf5234bf01dbd0adb007a57c32ffbcc57d2db7eac3979bb6'
NAME='بالائی ہمزہ'


def selected(metadata,language):
    return(isinstance(metadata,dict)and metadata.get('catalog_id')==IDENTITY
        and metadata.get('model_revision')==REVISION and metadata.get('engine')=='phoonnx'
        and metadata.get('pipeline')=='piper_native'and metadata.get('phoneme_type')=='espeak'
        and metadata.get('model_sha256')==MODEL_SHA256
        and metadata.get('model_config_sha256')==CONFIG_SHA256
        and metadata.get('sample_rate')==22050 and language in('ur','ur_PK','ur-PK'))


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    result=[]
    for raw,words,kind in packet:
        if words is None and isinstance(raw,str)and '\u0654'in raw:
            for ch in raw:
                result.append((ch,NAME,'bundled_urdu_aegis_explicit_above_hamza')
                    if ch=='\u0654'else(ch,None,'unresolved'))
        else:result.append((raw,words,kind))
    return result
