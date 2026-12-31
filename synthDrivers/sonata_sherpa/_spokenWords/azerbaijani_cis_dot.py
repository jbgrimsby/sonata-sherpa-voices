"""Exact unresolved dot component on the authenticated CIS Azerbaijani pair.

Keyes/Keyman native technical descriptor,not a Xinaliq alphabet name.
Only already-received U0307 spelling packets;no missing-parent reconstruction,
whole-letter recasing,ordinary text,neighbour splitting or dictionary repeat.
"""
IDENTITY='silero-v5_cis_base_nostress-az'
FAMILY='silero-model-b5f00f72705d07e449d569b15c1b6c6f1ab7b7d1aa8b48ca7c02f38984af4b5e'
RUNTIME_SHA256='20106f4f9c4d6f521dd8fe5820ab6e3843054d495844dd50f7ea2badca30154a'
NAME='yuxarıdakı nöqtə'

def selected(metadata,language):
    return(isinstance(metadata,dict)and language=='az'
        and metadata.get('catalog_id')==IDENTITY and metadata.get('engine')=='silero'
        and metadata.get('runtime_sha256')==RUNTIME_SHA256
        and metadata.get('_silero_artifact_key')==FAMILY
        and metadata.get('_silero_graph_files_verified')is True
        and metadata.get('speakers')=={'0':'aze_gamat'})

def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    return [(raw,NAME,'bundled_azerbaijani_cis_explicit_dot_above')
            if raw=='\u0307'and words is None else(raw,words,kind)
            for raw,words,kind in packet]
