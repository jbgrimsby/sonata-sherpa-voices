"""Sourced Lower Sorbian letter name on the checked released dsb speaker only."""
import hashlib
from pathlib import Path

IDENTITY='vits-piper-sr_RS-serbski_institut-medium'
MODEL='sr_RS-serbski_institut-medium.onnx'
MODEL_SHA256='97618631d85678c5e6309146910968718351e6188b5f9a56c981e47c7a3dcc26'
VERIFIED='_verified_serbski_spelling_graph'
NAMES={'ě':'ět','Ě':'ět'}


def bind(metadata,folder):
    """Bind actual bytes once at discovery, not a profile claim/per keystroke."""
    metadata.pop(VERIFIED,None)
    if not(metadata.get('catalog_id')==IDENTITY and metadata.get('engine')=='vits'
           and metadata.get('model')==MODEL and metadata.get('language')=='sr_RS'
           and metadata.get('speakers')=={'0':'dsb','1':'hsb'}):return
    path=Path(folder)/MODEL
    try:
        if path.stat().st_size!=76682531:return
        with path.open('rb')as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    except OSError:return
    if actual==MODEL_SHA256:metadata[VERIFIED]=actual


def repair(packet,text,language,metadata,speaker):
    if not(isinstance(metadata,dict)and metadata.get('catalog_id')==IDENTITY
           and metadata.get('engine')=='vits'and metadata.get('model')==MODEL
           and metadata.get(VERIFIED)==MODEL_SHA256 and language=='sr_RS'
           and speaker=='dsb'):return packet
    # Case/pitch commands remain outside this packet; no new uppercase name.
    return [(raw,NAMES[raw],'bundled_serbski_dsb_explicit_letter_name')
            if words is None and raw in NAMES else(raw,words,kind)
            for raw,words,kind in packet]
