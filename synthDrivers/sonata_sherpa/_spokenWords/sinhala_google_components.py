"""Twenty-five sourced received spelling components on exact Sinhala Google Piper.

Not restoration of the generic withdrawn table or original-parent inference.
Complete readings win;unknown neighbours stay unknown;ordinary text untouched.
"""
IDENTITY='vits-piper-si_LK-google-medium'
REVISION='piper-7d1912925c997866f80a3948d2122926c87a6058-native-v1'
MODEL_SHA256='dc957b3851683c0f036490bf4cd5e951faa7bc6cf207a539dd9f54427abdd530'
CONFIG_SHA256='6f058dca09261ad6619b2724c322c5a5f3aa8f9182e8f7ce0e436baabbfdc33c'
NAMES={**{ch:ch+' යන්න'for ch in 'අආඉඋඌ'},'ි':'කෙටි ඉස්පිල්ල','ී':'දික් ඉස්පිල්ල','ෙ':'කොම්බුව','ු':'පාපිල්ල','ූ':'දිග පාපිල්ල',
    'ා':'ඇලපිල්ල','ැ':'ඇදපිල්ල','ෑ':'දිග ඇදපිල්ල','ෘ':'ගැටය සහිත ඇලපිල්ල',
    'ේ':'කොම්බුව හා හල් ලකුණ','ෛ':'කොම්බු දෙක','ො':'කොම්බුව හා ඇලපිල්ල',
    'ෝ':'කොම්බුව හා හල් ලකුණ සහිත ඇලපිල්ල','ෞ':'කොම්බුව හා ගයනුකිත්ත','ෲ':'ගැටය සහිත ඇලපිලි දෙක',
    '්':'හල් ලකුණ','ෟ':'ගයනුකිත්ත','ෳ':'ගැටය සහිත ගයනුකිත්ත',
    'ං':'අනුස්වාරය','ඃ':'විසර්ගය'}

# Exact canonical equivalents INSIDE one already-received unresolved packet.
# Longest first;never join separate requests or normalize ordinary text.
CANONICAL_COMPONENTS=(('ෝ','ෝ'),('ේ','ේ'),('ො','ො'),('ෞ','ෞ'))


def selected(metadata,language):
    return(isinstance(metadata,dict)and metadata.get('catalog_id')==IDENTITY
        and metadata.get('model_revision')==REVISION and metadata.get('engine')=='phoonnx'
        and metadata.get('pipeline')=='piper_native'and metadata.get('phoneme_type')=='espeak'
        and metadata.get('model_sha256')==MODEL_SHA256
        and metadata.get('model_config_sha256')==CONFIG_SHA256
        and metadata.get('sample_rate')==22050 and language in('si','si_LK','si-LK'))


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    result=[]
    for raw,words,kind in packet:
        if words is None and isinstance(raw,str)and any(ch in NAMES for ch in raw):
            index=0
            while index<len(raw):
                unit=key=raw[index]
                for sequence,canonical in CANONICAL_COMPONENTS:
                    if raw.startswith(sequence,index):
                        unit,key=sequence,canonical
                        break
                result.append((unit,NAMES[key],'bundled_sinhala_google_explicit_component_name')
                    if key in NAMES else(unit,None,'unresolved'))
                index+=len(unit)
        else:result.append((raw,words,kind))
    return result
