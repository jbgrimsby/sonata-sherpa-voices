"""Pure pinned optional public Persian-v2 catalog/install contract.

Acoustics CC BY-NC4.0,original authors;G2P MIT/Elnaz Rahmati. No permission
or training-source clearance inferred from a working export.
"""
import hashlib,json,math,struct
from pathlib import Path
ID='pocket-farsi-v2-public'
BUNDLE='persian-v2-public-087cf633'
ARCHITECTURE='persian-v2-public-growing-kv'
REVISION='087cf633b8f32ead9225e9621b062f76b7c328e8'
SOURCE_REVISION='134cad15209415c2973f713a5c4c400b95f9bb02'
REPO='mrfakename/pocket-tts-farsi-v2-ONNX'
# Whole80ms encoder frames within the author's <=5second limit. Never cut a
# last phoneme merely to round an already encoded reference down to that grid.
REFERENCE_SECONDS=62*1920/24000
ASSETS={
 'README.md':(4076,'678031f6912fed6ea0b51977f54be16520b508573ab7f545a1f2ca97d94f496d'),
 'config.json':(261,'c1f0a6b90326edf3e9a804cdd54efb1a69bcd9a55aa60b5f5994fc7f4c9bac07'),
 'onnx/flow_lm_step.onnx':(341292194,'6c5998e18fe69248a3428b3105c7f0761570d33ca8cedf137d731f7b6e64922e'),
 'onnx/voice_encoder.onnx':(39186558,'65db5e978078273260eb4fb6f057ca9873c159af3f7434652481f86313d40a6c'),
 'onnx/mimi_decoder.onnx':(41273884,'761f126277b097f9b0403a77152ac60d77c282b53b15f30133bbf2216becfc55'),
 'onnx/g2p_encoder.onnx':(13407676,'9034292ead6e2e97d8455fdbcb1a3865761cb900a757973ca342eda82f44b070'),
 'onnx/g2p_decoder.onnx':(20507600,'9db00f67d04d4e7a41ea84f44341c1ebbd17bab8facf383971b771e7e4aa003b'),
 'text_embeddings.f16.bin':(8194048,'249de195a0b22f7ced9aec15cb494edf022ea8e7268b77367856ef677e140d87'),
 'latent_proj.f32.bin':(131072,'6e4422c7292e2f54800313ae5affd5c9e5c19af4889ef9d2f7a977f4495e0f18'),
 'bos_emb.f32.bin':(128,'789944ea71f4adc28e027bfb244e76e1b0c1070112ffd6d9a4ce8c641f6e7d10'),
 'tokenizer_ph.model':(301825,'603a537ad7d369aa7077b6c0fd20aaad86658448e59c4d1b0050e4c01a22fbed'),
 'voices/hello.wav':(206286,'d7feec30f23ccd08177b4621fcedbd2794d023e603d66d3378a461d2edf65814'),
 'voices/hello.f32.bin':(225280,'161568c737a16574274f9782d866b029a49f6d49d9cefae5fe7f7a70c492c556'),
}

def definition():
    return dict(profile=dict(id=ID,catalog_id=ID,catalog_engine='Pocket Persian v2',engine='pocket_native',
        name='Pocket Persian v2',language='fa_IR',display_language='Persian',sample_rate=24000,quality='Public FP32 ONNX',
        pocket_bundle=BUNDLE,model_dir='public',tokenizer='public/tokenizer_ph.model',
        model_revision=REVISION,voice_cloning=True,
        speakers={'0':'Author prompt'},voice_banks={'0':'voices/Author prompt.npy'},default_speaker=0,
        source='Declared base:mehdi-hf/pocket-tts-farsi-v2 (public card does not pin exact base weights revision). Controlled reference source:'+SOURCE_REVISION+';public export:https://huggingface.co/'+REPO+'/tree/'+REVISION,
        license='Original Persian acoustics/voice cloning:CC BY-NC4.0,noncommercial,original authors. G2P:Homo-GE2PE,Elnaz Rahmati et al.,MIT;Kyutai architecture MIT. Original model discloses YouTube,Filimo andManaTTS sources;training subset,recording/prompt rights and voice consent are not independently cleared. Export-format availability is not rights clearance.',
        limitations='Optional v2 alongside existing Pocket Persian v1,not a replacement or native pronunciation approval. New v2 banks only,<=4.96s whole-frame references;v1 and English banks are incompatible. The public graph has one fused LSD step and fixed EOS -2;other models global LSD/EOS settings remain stored and unchanged. Shared upstream number words required;isolated short-number ASR is non-discriminating against accepted controls,not proof of a v2 numbering defect. Generation/content variability remains possible;bounded tiny-generation recovery is not a pronunciation guarantee. Raw unsupported symbols/foreign script fail explicitly. Noncommercial terms and source/recording-rights limitations apply.',
        components={'persian_v2_public':1}),catalog_url='https://huggingface.co/'+REPO+'/tree/'+REVISION,files={
            'public/'+name:dict(url='https://huggingface.co/'+REPO+'/resolve/'+REVISION+'/'+name,size=size,sha256=digest)
            for name,(size,digest)in ASSETS.items()})

def materialize(root,voice_embedding):
    """Pure NPY envelope around an independently verified publisher embedding.

    No neural work/NumPy in Manager's UI process;never convert an old/user bank.
    The caller supplies ONLY the exact fixed public starter file after hash
    verification. This is a private installation,not bundled redistribution.
    """
    root=Path(root);data=Path(voice_embedding).read_bytes()
    if (len(data)!=225280 or hashlib.sha256(data).hexdigest()!=ASSETS['voices/hello.f32.bin'][1]
        or not all(math.isfinite(v[0])for v in struct.iter_unpack('<f',data))):
        raise ValueError('Invalid public Persian starter data')
    folder=root/'voices';folder.mkdir(exist_ok=True);path=folder/'Author prompt.npy'
    header=repr(dict(descr='<f4',fortran_order=False,shape=(1,55,1024))).encode('ascii')
    header+=b' '*((16-(10+len(header)+1)%16)%16)+b'\n'
    with path.open('xb')as output:output.write(b'\x93NUMPY\x01\x00'+struct.pack('<H',len(header))+header+data)
    from sonata_pocket_languages import write_metadata
    write_metadata(path,BUNDLE,dict(reference_language='fa',source='Original author public hello prompt;public exporter verified embedding',
        source_revision=REVISION,license='CC BY-NC4.0;no independent speaker/recording rights clearance'))
    (root/'public/bundle.json').write_text(json.dumps(dict(architecture=ARCHITECTURE,bundle_name=BUNDLE,
        public_revision=REVISION,reference_seconds=REFERENCE_SECONDS),sort_keys=True),'utf8')
    return path
