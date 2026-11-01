"""Pinned Arbo MCU download/pack contract; standard library only, no inference.

The model's public sanoTTS q8 metadata describes the existing PiperLite graph.
Installation dequantizes its W8 tensors to the already-supported FP16 pack. No
upstream program is downloaded/executed, and no model is loaded inside NVDA.
"""
import hashlib
import json
import math
from pathlib import Path
import struct

REVISION='f628060f0a3afdf86019c99eb057dcecb824d294'
MODEL_REVISION='arbo-'+REVISION[:12]+'-fp16-v1'
BASE='https://raw.githubusercontent.com/ARBO-TEAM/arboTTS/'+REVISION
BUNDLE='mcu_bilingual_arbo_kokoro_745k_q8.bin'
ASSETS={
    BUNDLE:(1592188,'cb65bd8c3e041bc59d71224c8943bf0002aeb64ceab1a558bb874b251b60ed71',BASE+'/arbotts/models/'+BUNDLE),
    'phoneme_map.json':(7498,'3f1108d71d9d9c2f790f78381bd791e2fd5cf2c18fa6b4d6b17a6916acf83e25',BASE+'/arbotts/models/phoneme_map.json'),
    'MODEL-LICENSE.txt':(1066,'6cd88adc8bb4cc0ab80deb563cff09a36bdccb620d4c112a6fe5b6c08e8a0b02',BASE+'/LICENSE'),
}
WEIGHTS_BYTES=3130328
WEIGHTS_SHA='9afa5332a446f20fa2dacc4366238994a20c6929d8dc078709d3473c92856017'
LOCALES={'sanotts-arbo-en':('en-us','English (United States)'),
         'sanotts-arbo-id':('id-id','Indonesian')}
TERMS=('MIT; Copyright 2026 ARBO-TEAM. ArboTTS MCU bilingual voice, distilled from '
       'Kokoro and Arbo student models using the sanoTTS/PiperLite format. Kokoro '
       'teacher weights are Apache-2.0. Preserve attribution and the downloaded '
       'MODEL-LICENSE.txt and MODEL-NOTICE.txt. One fixed voice, not voice cloning. '
       'Sonata converts the public INT8 bundle to an approximately 3 MB FP16 pack '
       'at installation and uses its existing sanoTTS runtime; no account, '
       'PyTorch or upstream executable is needed. English and Indonesian are '
       'separate selectable profiles. No voice-owner endorsement is implied.')
NOTICE=('ArboTTS MCU bilingual voice\nCopyright 2026 ARBO-TEAM\n'+BASE+'\n'
        'Original bundle SHA256 '+ASSETS[BUNDLE][1]+'\n'
        'Published under the repository MIT licence; see MODEL-LICENSE.txt.\n'
        'Kokoro teacher: https://huggingface.co/hexgrad/Kokoro-82M (Apache-2.0).\n'
        'Format: sanoTTS by Ampixa, https://github.com/Ampixa/sanoTTS .\n'
        'Sonata adaptation: dequantized original INT8 weights into the existing\n'
        'FP16 voice-pack format; floating-point activations instead of MCU W8A12.\n'
        'The original upstream executable is not installed or executed.\n')


def profile(identity):
    lang,label=LOCALES[identity]
    return dict(id=identity,catalog_id=identity,catalog_engine='sanoTTS',engine='sanotts',
        name='Arbo MCU',language=lang.replace('-','_'),display_language=label,
        quality='MCU 1.56M',voice_dir='.',sano_voice=identity,sample_rate=22050,
        speakers={},model_revision=MODEL_REVISION,components={'arbo_mcu_pack':1},
        license=TERMS,source='ARBO-TEAM ArboTTS; sanoTTS/PiperLite format by Ampixa')


def catalog_entries():
    entries=[]
    for identity,(lang,label) in LOCALES.items():
        data=profile(identity)
        data.update(engine='sanoTTS',language=label,lang=lang,speakers=1,
            arbo_mcu_native=True,sanotts_native=True,url='https://github.com/ARBO-TEAM/arboTTS',
            required_components={'arbo_mcu_pack':1},
            required_files={'manifest.json':0,'weights.fp16.bin':WEIGHTS_BYTES,
                            'piper-phoneme-config.json':0,'MODEL-LICENSE.txt':1066,'MODEL-NOTICE.txt':0},
            download_size=sum(a[0] for a in ASSETS.values()))
        entries.append(data)
    return entries


def verify_inputs(root):
    root=Path(root)
    for name,(size,digest,_) in ASSETS.items():
        path=root/name
        if path.stat().st_size!=size or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('Arbo MCU checksum/size mismatch: '+name)


def convert(root,identity):
    """Convert only the pinned graph to the existing pack, without NumPy/Torch."""
    root=Path(root);verify_inputs(root)
    bundle=(root/BUNDLE).read_bytes()
    h=struct.unpack_from('<16I',bundle)
    if h[:3]!=(0x534e5456,1,len(bundle)):raise ValueError('Arbo bundle header')
    sections=[]
    for i in range(4):
        off,n=h[4+2*i:6+2*i]
        if off<64 or off%4 or not 0<n<=len(bundle)-off:raise ValueError('Arbo section range')
        sections.append(bundle[off:off+n])
    fm,fw,dm,dw=sections
    fh=struct.unpack_from('<19i',fm)
    if fh!=(0x534e4651,1,141,64,3,5,679,80,141,96,3,4,5,192,0,0,0,62,26):
        raise ValueError('Unsupported Arbo frontend graph')
    dh=struct.unpack_from('<10if2i',dm)
    if dh!=(0x534e5051,1,192,160,80,40,20,0,0,9,0.25,46,39):
        raise ValueError('Unsupported Arbo decoder graph')
    def block(prefix,width,kernel):
        return [(prefix+'.scale',(1,),0),
            (prefix+'.net.0.weight',(width,width,kernel),0),(prefix+'.net.0.bias',(width,),0),
            (prefix+'.net.2.weight',(width,width,kernel),0),(prefix+'.net.2.bias',(width,),0)]
    duration=[('embedding.weight',(141,64),0),('input_proj.weight',(64,67),0),('input_proj.bias',(64,),0)]
    for i in range(3):duration+=block(f'blocks.{i}',64,5)
    duration += [('output.weight',(1,64),0),('output.bias',(1,),0)]
    acoustic=[('embedding.weight',(141,96),0),('token_input_proj.weight',(96,98),0),('token_input_proj.bias',(96,),0)]
    for i in range(3):acoustic+=block(f'token_blocks.{i}',96,5)
    acoustic += [('frame_input_proj.weight',(96,99),0),('frame_input_proj.bias',(96,),0)]
    for i in range(4):acoustic+=block(f'frame_blocks.{i}',96,5)
    acoustic += [('output.weight',(192,96),0),('output.bias',(192,),0)]
    decoder=[('pre.weight',(160,192,7),0),('pre.bias',(160,),0)]
    for i,(inc,outc,k) in enumerate(zip((160,80,40),(80,40,20),(16,16,8))):
        decoder += [(f'up{i}.weight',(inc,outc,k),1),(f'up{i}.bias',(outc,),0)]
        for branch,kernel in enumerate((3,5,7)):
            for conv in (1,2):
                prefix=f'res{i}.0.blocks.{branch}.conv{conv}'
                decoder += [(prefix+'.weight',(outc,outc,kernel),0),(prefix+'.bias',(outc,),0)]
    decoder += [('post.weight',(1,20,7),0),('post.bias',(1,),0)]
    raw=bytearray();components={}
    def pack(meta,weights,header_bytes,acts,count,groups):
        cursor=header_bytes+4*acts;pool_header=cursor+count*20
        pool_n=struct.unpack_from('<i',meta,pool_header)[0]
        pool=struct.unpack_from('<'+str(pool_n)+'f',meta,pool_header+4)
        slot=0
        for component,config,specs in groups:
            entries=[]
            for name,shape,axis in specs:
                kind,off,size,aux,naux=struct.unpack_from('<5i',meta,cursor+20*slot);slot+=1
                if size!=math.prod(shape) or off<0:raise ValueError('Arbo tensor shape')
                if kind not in (0,1,2):raise ValueError('Arbo tensor kind')
                if kind==1:
                    if off+size>len(pool):raise ValueError('Arbo float range')
                elif off+size>len(weights) or naux!=shape[axis] or aux<0 or aux+naux>len(pool):
                    raise ValueError('Arbo weight range')
                start=len(raw);raw.extend(b'\0'*(size*2));stride=math.prod(shape[axis+1:])
                for j in range(size):
                    if kind==1:value=pool[off+j]
                    else:
                        q=weights[off+j];q=q-256 if q>=128 else q
                        value=q*pool[aux+(j//stride)%shape[axis]]
                        value=struct.unpack('<f',struct.pack('<f',value))[0]
                    if not math.isfinite(value):raise ValueError('Arbo nonfinite weight')
                    struct.pack_into('<e',raw,start+2*j,value)
                entries.append(dict(name=name,shape=shape,dtype='float16',offset_bytes=start,nbytes=2*size))
            components[component]=dict(config=config,tensors=entries)
        if slot!=count:raise ValueError('Arbo tensor count')
    pack(fm,fw,76,26,62,[
        ('duration',dict(architecture='duration_conv',vocab_size=141,hidden=64,depth=3,max_tokens=679,max_duration=80),duration),
        ('acoustic',dict(architecture='token_context',vocab_size=141,hidden=96,token_depth=3,depth=4,out_channels=192),acoustic)])
    pack(dm,dw,52,39,46,[('decoder',dict(variant='piperlite',channels=[160,80,40,20],res_layers=1),decoder)])
    if len(raw)!=WEIGHTS_BYTES or hashlib.sha256(raw).hexdigest()!=WEIGHTS_SHA:
        raise ValueError('Arbo converted-weight verification failed')
    lang=LOCALES[identity][0]
    config=json.loads((root/'phoneme_map.json').read_text('utf-8'))
    config['espeak']['voice']='en-us' if lang=='en-us' else 'id'
    manifest=dict(format='roota.raw-fp16.v1',sample_rate=22050,
        weights_file='weights.fp16.bin',weights_size_bytes=len(raw),weights_sha256=WEIGHTS_SHA,
        components=components,inference={'duration_length_scale':1.25 if lang=='en-us' else 1.0},
        frontend={'included_config':'piper-phoneme-config.json'})
    (root/'weights.fp16.bin').write_bytes(raw)
    (root/'manifest.json').write_text(json.dumps(manifest,indent=2),'utf-8')
    (root/'piper-phoneme-config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),'utf-8')
    (root/'MODEL-NOTICE.txt').write_text(NOTICE,'utf-8')
    verify(root)


def verify(root):
    root=Path(root)
    weights=root/'weights.fp16.bin'
    if weights.stat().st_size!=WEIGHTS_BYTES or hashlib.sha256(weights.read_bytes()).hexdigest()!=WEIGHTS_SHA:
        raise ValueError('Arbo installed weights mismatch')
    for name in ('manifest.json','piper-phoneme-config.json','MODEL-LICENSE.txt','MODEL-NOTICE.txt'):
        if not (root/name).is_file() or not (root/name).stat().st_size:raise ValueError('Missing Arbo file: '+name)
