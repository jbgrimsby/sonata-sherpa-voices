"""Exact received Htet spelling signs, not an attached-syllable rewrite.

Grade9 Myanmar textbook PDFp9 explicitly isolates the four medials and names
them with attached examples ကျ/ကြ/လွ/လှ; PDFp11 isolates visible asat and
identifies အသတ် in native writing. Whole syllables/unknown marks stay owned
by the existing native path; never infer a lost parent or join indexes.
"""
IDENTITY='zero-nara-htet-myat-medium'
REVISION='f77a85b22aee74ee53d48222334ac49585b4d9c8'
NAMES={'\u103b':'ယပင့်','\u103c':'ရရစ်','\u103d':'ဝဆွဲ','\u103e':'ဟထိုး','\u103a':'အသတ်'}


def selected(metadata,language):
    return(isinstance(metadata,dict)and metadata.get('catalog_id')==IDENTITY
        and metadata.get('model_revision')==REVISION and metadata.get('engine')=='phoonnx'
        and metadata.get('pipeline')=='zero_nara_onnx'and metadata.get('model')=='encoder.onnx'
        and metadata.get('sample_rate')==24000 and language in('my','my_MM','my-MM'))


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    return[(raw,NAMES[raw],'bundled_burmese_htet_explicit_mark_name')
           if words is None and raw in NAMES else(raw,words,kind)
           for raw,words,kind in packet]
