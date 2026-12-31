"""Pinned install contracts;only explicitly approved offers are listed.

Only original immutable upstream model/data downloads. No code/wheel fetch,
remote execution,converted-weight hosting or global frontend update.
"""
import copy
import importlib.util
from pathlib import Path
import sys

DATA = {'zero-nara-htet-myat-medium': {'profile': {'id': 'zero-nara-htet-myat-medium', 'catalog_id': 'zero-nara-htet-myat-medium', 'catalog_engine': 'Zero Nara', 'name': 'Htet Myat (Burmese)', 'engine': 'phoonnx', 'pipeline': 'zero_nara_onnx', 'model': 'encoder.onnx', 'language': 'my_MM', 'display_language': 'Burmese', 'sample_rate': 24000, 'speakers': {'0': 'Htet Myat'}, 'default_speaker': 0, 'model_revision': 'f77a85b22aee74ee53d48222334ac49585b4d9c8', 'license': 'Publisher Apache-2.0;Nara/Kokoro-derived acoustic architecture and VoxCPM2 synthetic-source notices retained. Exact historical Kokoro base not identified;not independent recording/model rights clearance.', 'components': {'zero_nara_onnx': 1}, 'source': 'https://huggingface.co/amkyawdev/zero-onnx-myanmar/tree/f77a85b22aee74ee53d48222334ac49585b4d9c8'}, 'files': {'metadata.json': {'url': 'https://huggingface.co/amkyawdev/zero-onnx-myanmar/resolve/f77a85b22aee74ee53d48222334ac49585b4d9c8/Htet%20Myat/voice.json', 'size': 46300, 'sha256': '4f9d724b894d9ad17f055361b465addf4a2b6f20c0b63ae9592a6665015c5c2f'}, 'encoder.onnx': {'url': 'https://huggingface.co/amkyawdev/zero-onnx-myanmar/resolve/f77a85b22aee74ee53d48222334ac49585b4d9c8/Htet%20Myat/encoder.onnx', 'size': 78268090, 'sha256': 'c9ddd2726904c91a56f3dc9bb43bbf3e75a6f472a820e4e61db4e25af617b5bd'}, 'decoder.onnx': {'url': 'https://huggingface.co/amkyawdev/zero-onnx-myanmar/resolve/f77a85b22aee74ee53d48222334ac49585b4d9c8/Htet%20Myat/decoder.onnx', 'size': 111686677, 'sha256': '408df3eb84f516d27a2a09d416572ca58712412148c5fd2fd403df225c727f48'}}}, 'opentts-uk-five-medium': {'profile': {'id': 'opentts-uk-five-medium', 'catalog_id': 'opentts-uk-five-medium', 'catalog_engine': 'OpenTTS UK', 'engine': 'phoonnx', 'pipeline': 'opentts_uk_onnx', 'name': 'OpenTTS Ukrainian (five voices)', 'model': 'model.onnx', 'language': 'uk_UA', 'sample_rate': 22050, 'model_revision': 'ead54687ce5b5e3590672b0eef3307495465cdda', 'speakers': {'0': 'kateryna', '1': 'lada', '2': 'mykyta', '3': 'oleksa', '4': 'tetiana'}, 'default_speaker': 0, 'dictionary_format': 'marisa', 'stress_backend': 'onnx-context-dictionary-v1', 'stress_model_revision': 'cb1594ddf81928e678a3a7ee7a22415e6e3a218f', 'components': {'opentts_uk': 2, 'uk_stress': 'cb1594dd'}, 'source': 'https://huggingface.co/Yehor/opentts-uk-piper/tree/ead54687ce5b5e3590672b0eef3307495465cdda', 'license': 'Publisher model CC BY-NC4.0. Kateryna recordings CC BY-NC4.0;Lada/Mykyta/Oleksa/Tetiana Apache2.0;publisher states speaker consent. Hi-Fi TTS reader92 base CC BY4.0. Dictionary/IPA and neural stress models MIT;stressonnx export Apache2.0. Context accentor training text is lang-uk News:publisher cites fair-use statistical/scientific analysis with no explicit row licence. Notices are not independent rights clearance;noncommercial model restriction remains.'}, 'files': {'stress.trie': {'url': 'https://raw.githubusercontent.com/lang-uk/ukrainian-word-stress/541d33edf89042913006c50968f91fd48a2b71db/ukrainian_word_stress/data/stress.trie', 'size': 12584944, 'sha256': 'c84b7add428b9fc1698b3abdac5a13f53361114d687eaa9b5e6116f1ca4fbbec'}, 'model.onnx': {'url': 'https://huggingface.co/Yehor/opentts-uk-piper/resolve/ead54687ce5b5e3590672b0eef3307495465cdda/uk_UA-opentts-medium.onnx', 'size': 77062245, 'sha256': '856913d03187bacc59315bcc9d4c02a21316b465ea1611f76f76a3838c67cade'}, 'model.onnx.json': {'url': 'https://huggingface.co/Yehor/opentts-uk-piper/resolve/ead54687ce5b5e3590672b0eef3307495465cdda/uk_UA-opentts-medium.onnx.json', 'size': 5865, 'sha256': '08c929640662c9b0ccc416f4c9f23e042ced320f0a51da108c8caedfdcff7191'}, 'stress/word/accentor.onnx': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr/accentor.onnx', 'size': 74749, 'sha256': '1de8dc05665c457da1ad448f081447aa4ca15a13a96a10cdf4b2b7295bca4d1f'}, 'stress/word/embedding.npy': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr/embedding.npy', 'size': 8364544, 'sha256': '95b4fab814cea91b4cb1d2bf7213ad1adddd102a8c6749642becf62e52155255'}, 'stress/word/exceptions.txt.gz': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr/exceptions.txt.gz', 'size': 352153, 'sha256': '8bfd4412a6c0588449f419cbfa334d32c2285e3652cff9ada3052b82491a8104'}, 'stress/word/ngram_dict.txt.gz': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr/ngram_dict.txt.gz', 'size': 727379, 'sha256': 'a8a8ad82b57e30f536c60c8bc9be45cf1d593118cce58f10fad6afcbc35ca6f3'}, 'stress/word/meta.json': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr/meta.json', 'size': 1776, 'sha256': 'af135d0f9d5260c7299d9a6b6713d37115e0758fc755e52ed302da7e746a6067'}, 'stress/word/LICENSE.silero-stress': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr/LICENSE.silero-stress', 'size': 1075, 'sha256': '2e63e9a38b6e8fc0c7bc37ce174caca1862870856c6daf5697cfb785e925520b'}, 'stress/context/encoder.onnx': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr_accentor/encoder.onnx', 'size': 17928630, 'sha256': 'b31e50f616d2849c7ca81887f4cef18c816d8a8ff5a5181b60c8f820b69c9097'}, 'stress/context/decoder.onnx': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr_accentor/decoder.onnx', 'size': 26414847, 'sha256': '242d8c5b15a3894c5e2bc32a4a785b90c22052cc6bb5bfdaaf2fd3f06b0f0574'}, 'stress/context/vocab.txt': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr_accentor/vocab.txt', 'size': 44106, 'sha256': '4aab551cb7cd3b3c1d031d0ae14c485fbe0805cbe751ec508c0f6eba617f68f3'}, 'stress/context/meta.json': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr_accentor/meta.json', 'size': 1435, 'sha256': 'd8053182c04d6d606f6c4ff9e5d108ea88e17bee13991a63c6ddb828d52bedbc'}, 'stress/context/LICENSE.ukrainian-accentor-transformer': {'url': 'https://huggingface.co/TigreGotico/stressonnx-models/resolve/cb1594ddf81928e678a3a7ee7a22415e6e3a218f/ukr_accentor/LICENSE.ukrainian-accentor-transformer', 'size': 1074, 'sha256': '90c3c058f9ab52ce5389a60639cc13b50cc96d4866babd2b33fbcdfa5c8b0e5a'}, 'stress/context/tokenizer.model': {'url': 'https://huggingface.co/theodotus/ukrainian-accentor-transformer/resolve/5289b00e07f0aa8678825cca59684b1fb0ec8c3c/tokenizer.model', 'size': 314495, 'sha256': '67f5dae88e72d41ab65e33db327d419925870a8ee9c5e7e01a627f48f45295bf'}}}}

_DEFINITIONS={
    'vits-mms-fao-willwade':'sonata_faroese_mms',
    'pocket-farsi-v2-public':'sonata_persian_public',
    **{'vits-coqui-'+suffix: 'sonata_'+language+'_coqui' for suffix,language in (
        ('es-css10','spanish'),('da-cv','danish'),('fr-css10','french'),
        ('nl-css10','dutch'),('fi-css10','finnish'),('cs-cv','czech'),
        ('lt-cv','lithuanian'),('bg-cv','bulgarian'),('sk-cv','slovak'),
        ('ro-cv','romanian'),('sl-cv','slovenian'),('mt-cv','maltese'),
        ('ga-cv','irish'))},
    'vits-coqui-sv-cv':'sonata_coqui_optional',
    'vits-coqui-hr-cv':'sonata_coqui_optional',
}


def definition(identity):
    if identity in _DEFINITIONS:
        # Global plugins load before the synth adds libs to sys.path. Resolve
        # these pure bundled contracts beside this file,not by prior imports.
        dependency='sonata_coqui_optional'
        dependency_path=Path(__file__).with_name(dependency+'.py')
        shared=sys.modules.get(dependency)
        if shared is not None and Path(shared.__file__).resolve()!=dependency_path.resolve():
            raise ImportError('Different Sonata Coqui contract already loaded;restart required')
        if shared is None:
            dep_spec=importlib.util.spec_from_file_location(dependency,dependency_path)
            shared=importlib.util.module_from_spec(dep_spec)
            sys.modules[dependency]=shared
            try:dep_spec.loader.exec_module(shared)
            except Exception:
                sys.modules.pop(dependency,None)
                raise
        name=_DEFINITIONS[identity]
        spec=importlib.util.spec_from_file_location('_sonata_contract_'+name,Path(__file__).with_name(name+'.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module.definition(identity) if name=='sonata_coqui_optional' else module.definition()
    if identity not in DATA:raise ValueError('Unknown qualified language backend')
    return copy.deepcopy(DATA[identity])

# Preserve first-party attribution explicitly in installed Details,not just a
# shortened acoustic-family name. Unknown historical checkpoint is disclosed,
# not presented as a new licence restriction or independent legal clearance.
DATA['zero-nara-htet-myat-medium']['profile']['license']=(
    'Publisher Apache-2.0. Uses Nara Mini v1 by Nara contributors, '
    'https://naraaudio.app ; https://huggingface.co/YeeNyunn/nara-mini-v1 . '
    'Kokoro-derived architecture;VoxCPM2 synthetic speech source. Preserve '
    'applicable LICENSE/NOTICE attribution. Exact historical Kokoro base was '
    'not recorded;not independent model/recording rights clearance.')
DATA['zero-nara-htet-myat-medium']['profile']['limitations']=(
    'Qualified for ordinary Burmese reading. Shared character-name and spelling '
    'coverage is incomplete;some isolated letters or spelling requests may be '
    'unsupported. This is not complete Burmese character coverage or native '
    'pronunciation approval. No voice cloning.')


def offers():
    """Approved optional offers only;Ukrainian remains unlisted."""
    result=[]
    for identity in ('zero-nara-htet-myat-medium','pocket-farsi-v2-public','vits-coqui-ga-cv','vits-coqui-sv-cv','vits-coqui-hr-cv','vits-coqui-mt-cv','vits-coqui-sl-cv','vits-coqui-ro-cv','vits-coqui-sk-cv','vits-coqui-bg-cv','vits-coqui-lt-cv','vits-coqui-cs-cv','vits-coqui-fi-css10','vits-coqui-nl-css10','vits-coqui-fr-css10','vits-coqui-da-cv','vits-coqui-es-css10','vits-mms-fao-willwade'):
        spec=definition(identity);profile=spec['profile']
        item=dict(id=profile['id'],name=profile['name'],lang=profile['language'],
          language=profile['display_language'],url=spec.get('catalog_url',profile['source']),
          engine=profile['catalog_engine'],speakers=len(profile['speakers']),
          sample_rate=profile['sample_rate'],model_revision=profile['model_revision'],
          source=profile['source'],license=profile['license'],limitations=profile['limitations'],
          required_components=profile['components'],qualified_language_backend=True)
        if identity=='pocket-farsi-v2-public':
            item.update(quality=profile['quality'],voice_cloning=profile['voice_cloning'])
        elif identity.startswith('vits-coqui-'):
            item.update(quality=profile['quality'],language=profile['display_language'],voice_cloning=False,
                url='https://huggingface.co/csukuangfj/'+identity+'/tree/'+profile['model_revision'])
        elif identity=='vits-mms-fao-willwade':
            item.update(quality=profile['quality'],language=profile['display_language'],voice_cloning=False,
                required_files={'model.onnx':114016184,'tokens.txt':334},
                url='https://huggingface.co/willwade/mms-tts-multilingual-models-onnx/tree/'+profile['model_revision']+'/fao')
        result.append(item)
    return result
