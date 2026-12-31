"""Exact new Coqui work budgets and original grapheme rendering contract.

Native VITS inference is not interruptible mid-call. Keep each reviewed model's
owned work small using the existing lexical/grapheme boundary contract.
"""
import hashlib
import unicodedata
from pathlib import Path


PAIRS={
    'phoonnx-coqui-uk-mai':dict(
        revision='111da0ea8320e9f592fe806b2ae049913afe1f24',language='uk_UA',
        model='0d5ab20003e2e3dd07856e30dc6a989b0c9a7a6502db5df9a21d6be7e3fb8b48',
        config='0e6f60c35bc4f323fc6e4d7326db79d2a790fefa2b979b993703e2e1e7e0987f',source_cleaner=True),
    'phoonnx-coqui-pt-cv':dict(
        revision='e2c0a43bdc24e1628520001f9b1004aeb0611283',language='pt',
        model='b5c3c16661de8daaaabb895ed8f7e046c69dbcd48e1427400a6e7a3bcc1828b2',
        config='d9c4bf28dcd5e38ea59cf9318671d4bedd0c9f6f41f9ba8a83f59ca288a17793',source_cleaner=True),
    'phoonnx-coqui-it-mai-female':dict(
        revision='4055ca2b2632e214def5df7f058138d64ddbf926',language='it',
        model='c561707dc4ef1045f08714d7878371628888e0d51a015433958dbe3aa3b02811',
        config='7d2dcc6463dbd148dba84689eab4b95d58040c7508ef9313d22fbd84f75652c4',source_cleaner=False),
    'phoonnx-coqui-it-mai-male':dict(
        revision='b2df3a6ea96f3ddd69b03344b68641b9f3770be3',language='it',
        model='ec821207ec81e8e50809a11d6fca8fb12fbcdad439b21f90a8e5f0180bd097be',
        config='7d2dcc6463dbd148dba84689eab4b95d58040c7508ef9313d22fbd84f75652c4',source_cleaner=False),
    'phoonnx-coqui-ee-openbible':dict(
        revision='f7c9c35482ffdf9e12204a6693029f99a605bee0',language='ee',
        model='043abf6d12b1c3473073b571d76e147d81ec18530a19e8621128cc0bc3c7d394',
        config='4be2edaef16c24c4467f4496040815af5811754f1d460fe7bb14d9a5c64ccbd6',source_cleaner=False,work_limit=64),
    'phoonnx-coqui-ha-openbible':dict(
        revision='d04183ee7b2389c8bad3add8bf5eea63529ca891',language='ha',
        model='49ee88481fb91d9feb4377474b2ead38a1904d8316b445812a91b7b963bdbf43',
        config='7f25e29b67cb4652f30d34a60d76db879b9f9b6910d25e843b208896cdaa868b',source_cleaner=False,work_limit=64),
    'phoonnx-coqui-ln-openbible':dict(
        revision='46d471ee11714d0a36990cb0bba93fa609ec1e35',language='ln',
        model='9a53fb4b1d875ff8335bf8d36b00f83893b4db2c93776b1f3132b9b54818edd7',
        config='5b8f40a4aef225c3d093cd142241adee3636a835a339a77c8a3a858a230f3648',source_cleaner=False,work_limit=64),
    'phoonnx-coqui-yo-openbible':dict(
        revision='4a9e56ae6d0b2bdd021f27f7d87a549539006a56',language='yo',
        model='b71a35abc13d346fdae059d43a7df5258045552dd002110a82c3716e7d273c43',
        config='57fbfe71bb0033edbe9e8d390e6d4a9e3a90ffa2b427a47b98344fa0d768d4da',source_cleaner=False,work_limit=64),
    'phoonnx-coqui-tw-akuapem-openbible':dict(
        revision='23bb0b6d9b275868c92831883ce7ee21c98035c7',language='tw_GH',
        model='2aa3593f9d91cab4240bc2ad908d202075e090d0049f7f318171f60bf2c0bf9f',
        config='22a97037cf5fe3472f91de8d8564596443915c035338c8dcd216a50acf1c6e7d',
        source_cleaner=True,work_limit=64,source_noise=.333,source_noise_w=.333,prepared_numbers=True),
    'phoonnx-coqui-tw-asante-openbible':dict(
        revision='59627f7bdcce396cf1fe2be7e268c35283fb5b3e',language='tw_GH',
        model='9d730eab30b642f728982996b720384360f4e1bacb9631bf4b704edfcc7d11fa',
        config='2e8d2a6bf6d929b4184ebbdc417cc1c85b9cbbd00bb056489f0f3fe2d1a17376',
        source_cleaner=True,work_limit=64,source_noise=.333,source_noise_w=.333,prepared_numbers=True),
}
MAX_INFERENCE_CHARACTERS=240


def text_chunks(text,limit=MAX_INFERENCE_CHARACTERS):
    """Validate all partitions before yielding sound;rejoin is byte-identical."""
    from text_boundaries import safe_cut
    pieces=[]
    remaining=text
    while len(remaining)>limit:
        cut=safe_cut(remaining,limit)
        pieces.append(remaining[:cut])
        remaining=remaining[cut:]
    if remaining or not pieces:pieces.append(remaining)
    return tuple(pieces)


def configure(profile,root,voice=None):
    pair=PAIRS.get(profile.get('catalog_id'))
    if pair is None or profile.get('model_revision')!=pair['revision']:
        return None
    if (profile.get('language')!=pair['language'] or profile.get('phoneme_type')!='graphemes'
            or profile.get('alphabet')!='unicode'):
        raise ValueError('The bounded Coqui frontend does not match this exact model')
    for field,expected in (('model',pair['model']),('model_config',pair['config'])):
        with (Path(root)/profile[field]).open('rb')as stream:
            actual=hashlib.file_digest(stream,'sha256').hexdigest()
        if actual!=expected:
            raise ValueError('The bounded Coqui asset does not match its verified identity')
    if voice is not None and pair['source_cleaner']:
        if pair.get('prepared_numbers'):voice.phonemizer.normalizer=None
        _source_frontend(voice,pair.get('source_noise',.3),pair.get('source_noise_w',.3))
    if voice is not None and profile.get('catalog_id')=='phoonnx-coqui-it-mai-female':
        _reject_blank_only(voice)
    if pair.get('work_limit',MAX_INFERENCE_CHARACTERS)!=MAX_INFERENCE_CHARACTERS:
        from functools import partial
        return partial(text_chunks,limit=pair['work_limit'])
    return text_chunks


def _reject_blank_only(voice):
    """Exact verified female model only;never send an OOV-only blank to ONNX."""
    frontend=voice.phonemizer
    if getattr(frontend,'_sonata_it_blank_guard',False):return
    original=frontend.phonemize_lazy
    vocab=voice.config.tokenizer.vocabulary
    mapped=set(vocab.char2idx)-{vocab.pad,vocab.blank}
    def checked(text,language):
        for chunk in original(text,language):
            if chunk and not any(ch in mapped and ch.strip()for ch in chunk):
                raise ValueError('Italian female model cannot represent this literal;blank-only neural input rejected')
            yield chunk
    frontend.phonemize_lazy=checked
    frontend._sonata_it_blank_guard=True


def _source_frontend(voice,noise=.3,noise_w=.3):
    """Original Ukrainian4d6acddc/Portuguese3a1261ab:multilingual_cleaners,.3/.3.

    The caller first verifies exact graph/config/revision. Preserve the existing
    normalizer once (including its existing number owner), then use the bundled
    grapheme cleaner directly. Generic punctuation removal precedes this
    cleaner incorrectly and loses trained stop/comma IDs. No new dictionary
    pass,word rewrite,canonicalization or isolated-punctuation route.
    """
    phonemizer=voice.phonemizer
    if getattr(phonemizer,'_sonata_exact_coqui_source',False):return
    def phonemize_lazy(text,lang):
        if not text:return
        normalized=phonemizer.normalizer(text,lang) if phonemizer.normalizer else text
        cleaned=phonemizer.phonemize_string(normalized,lang)
        if cleaned and any(not c.isspace() and not unicodedata.category(c).startswith('P')for c in cleaned):
            yield list(cleaned)
    phonemizer.phonemize_lazy=phonemize_lazy
    voice.config.noise_scale=noise
    voice.config.noise_w_scale=noise_w
    phonemizer._sonata_exact_coqui_source=True
