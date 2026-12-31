# coding: utf-8
"""Catalog support for Sonata Sherpa Voices.

The manager follows Sonata Piper's model: obtain a machine-readable Piper
catalog from Hugging Face, cache it, then merge it with sherpa-native models.
"""
import json
import importlib.util
import re
import urllib.request
from urllib.parse import quote
from pathlib import Path

# Load the one pure download module without importing a synthesizer or UI package.
import importlib.util as _https_importlib
import sys as _https_sys
_https_path = Path(__file__).resolve().parents[2] / "libs/sonata_https.py"
network = _https_sys.modules.get("_sonata_https")
if network is None:
    _https_spec = _https_importlib.spec_from_file_location("_sonata_https", _https_path)
    network = _https_importlib.module_from_spec(_https_spec)
    _https_sys.modules[_https_spec.name] = network
    _https_spec.loader.exec_module(network)
elif Path(network.__file__).resolve() != _https_path.resolve():
    raise ImportError("A different Sonata download module is loaded; restart required")

PIPER_CATALOG_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/voices.json"
PIPER_PREFIX = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models"
SHERPA_ESPEAK_DATA_URL = f"{PIPER_PREFIX}/espeak-ng-data.tar.bz2"
TINY_TTS_RAW = "https://raw.githubusercontent.com/tronghieuit/tiny-tts/develop"
SANOTTS_VOICE_RELEASE = "https://github.com/Ampixa/sanoTTS/releases/download/voices-v1"
SANOTTS_NANO_RELEASE = "https://github.com/Ampixa/sanoTTS/releases/download/voices-v2"
PIPER_SAMPLES_PREFIX = "https://rhasspy.github.io/piper-samples/samples"
PIPER_RAW_SOURCES = json.loads((Path(__file__).resolve().parents[2] / "resources/piper-model-sources.json").read_text(encoding="utf-8"))
# Exclude withdrawn offers even when both upstream indexes are cached.
PIPER_RETIRED_OFFERS = frozenset({
    'es_ES-carlfm-x_low',
    'es_ES-mls_10246-low',
    'es_ES-mls_9972-low',
    'fr_FR-mls_1840-low',
    'nl_NL-mls_5809-low',
    'nl_NL-mls_7432-low',
    'pl_PL-bass-high',
    'pl_PL-bass-high-fp16',
    'pl_PL-bass-high-int8',
    'pl_PL-mls_6892-low',
})
# Keep their metadata for installed voices, but do not offer new downloads
# or updates. The Persian v1 offer covers both Fast and Standard.
WITHHELD_DOWNLOAD_IDS = frozenset({
    'glowtts-larynx-en-us-blizzard-fls-glow-tts',
    'glowtts-larynx-en-us-blizzard-lessac-glow-tts',
    'glowtts-larynx-en-us-glados-glow-tts',
    'glowtts-larynx-en-us-ljspeech-glow-tts',
    'glowtts-larynx-fr-fr-tom-glow-tts',
    'glowtts-larynx-sw-biblia-takatifu-glow-tts',
    'vits-piper-zh_CN-huayan-x_low',
    'pocket-tts-native-persian-6l-20261029',
})
PIPER_PREVIEW_AVAILABILITY = json.loads((Path(__file__).resolve().parents[2] / "resources/piper-preview-availability.json").read_text(encoding="utf-8"))
SHERPA_TTS_RELEASE_API = "https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/tags/tts-models"
OPENVOICEOS_PIPER_API = (
    "https://huggingface.co/api/models?author=OpenVoiceOS&search=pipertts"
    "&limit=100&full=true"
)
OPENVOICEOS_PIPER_RE = re.compile(
    r"^OpenVoiceOS/pipertts_([a-z]{2,3}-[A-Z]{2})_(.+)$"
)
# A repository must declare one of these licenses before it can appear in the
# manager. This deliberately excludes old or incomplete repositories whose
# model-weight permissions cannot be established.
OPENVOICEOS_PIPER_LICENSES = {
    "apache-2.0": "Apache-2.0",
    "bsd-3-clause": "BSD-3-Clause",
    "cc-by-4.0": "CC BY 4.0",
    "cc-by-nc-4.0": "CC BY-NC 4.0",
    "cc-by-nc-nd-4.0": "CC BY-NC-ND 4.0; noncommercial use only; attribution required; no derivatives",
    "cc0-1.0": "CC0 1.0",
    "mit": "MIT",
}
OPENVOICEOS_LANGUAGE_NAMES = {
    "de-DE": "German (Germany)",
    "en-GB": "English (United Kingdom)",
    "en-US": "English (United States)",
    "es-ES": "Spanish (Spain)",
    "fr-FR": "French (France)",
    "it-IT": "Italian (Italy)",
    "nl-NL": "Dutch (Netherlands)",
    "pt-BR": "Portuguese (Brazil)",
    "pt-PT": "Portuguese (Portugal)",
}
KITTEN_ASSET_RE = re.compile(
    r"^kitten-(nano|micro|mini)-([a-z]{2})-v(\d+)_(\d+)(?:-(fp16|fp32|int8))?\.tar\.bz2$",
    re.IGNORECASE,
)
POCKET_ONNX_REPO = "https://huggingface.co/KevinAHM/pocket-tts-onnx/resolve/main/onnx"
POCKET_OPTIMIZED_REVISION = "68487948d7f0faae84ac4c11ad566239ef98e667"
POCKET_OPTIMIZED_REPO = (
    "https://huggingface.co/stephvax/pocket-tts-onnx/resolve/"
    f"{POCKET_OPTIMIZED_REVISION}/onnx"
)
POCKET_HINDI_REPO = "https://huggingface.co/saryps-labs/pocket-tts-hindi/resolve/main/onnx"
POCKET_INDONESIAN_REPO = "https://huggingface.co/anak10thn/pocket-tts-indonesian/resolve/main/onnx"
POCKET_BIG_STANDARD = json.loads((Path(__file__).resolve().parents[2] / "resources/pocket_big_standard.json").read_text(encoding="utf-8"))

_labels_spec = importlib.util.spec_from_file_location('sonata_voice_display_labels',
    Path(__file__).resolve().parents[2] / 'synthDrivers/sonata_sherpa/voice_grouping.py')
_labels_module = importlib.util.module_from_spec(_labels_spec)
_labels_spec.loader.exec_module(_labels_module)
voice_display_name = _labels_module.voice_display_name
voice_display_language = _labels_module.voice_display_language
speaker_display_name = _labels_module.speaker_display_name
SERBSKI_ID = _labels_module.SERBSKI_ID
SERBSKI_DETAILS = _labels_module.SERBSKI_DETAILS

def _pocket_models():
    """Current official PocketTTS languages in the bundle-aware ONNX runtime."""
    variants = [
        ("english_2026-04", "English", "English Latest 2026-04", "en-us", "Latest distilled INT8", "alba"),
        ("french_24l", "French", "French Quality 24-layer", "fr-fr", "Quality 24-layer INT8", "estelle"),
        ("german", "German", "German Fast", "de-de", "Fast distilled INT8", "juergen"),
        ("german_24l", "German", "German Quality 24-layer", "de-de", "Quality 24-layer INT8", "juergen"),
        ("italian", "Italian", "Italian Fast", "it-it", "Fast distilled INT8", "giovanni"),
        ("italian_24l", "Italian", "Italian Quality 24-layer", "it-it", "Quality 24-layer INT8", "giovanni"),
        ("portuguese", "Portuguese", "Portuguese Fast", "pt-pt", "Fast distilled INT8", "rafael"),
        ("portuguese_24l", "Portuguese", "Portuguese Quality 24-layer", "pt-pt", "Quality 24-layer INT8", "rafael"),
        ("spanish", "Spanish", "Spanish Fast", "es-es", "Fast distilled INT8", "lola"),
        ("spanish_24l", "Spanish", "Spanish Quality 24-layer", "es-es", "Quality 24-layer INT8", "lola"),
    ]
    files = [
        "bundle.json",
        "bos_before_voice.npy",
        "flow_lm_flow_int8.onnx",
        "flow_lm_main_int8.onnx",
        "mimi_decoder_int8.onnx",
        "mimi_encoder.onnx",
        "text_conditioner.onnx",
        "tokenizer.model",
    ]
    models = [{
        "id": f"pocket-tts-native-{bundle}-int8",
        "name": f"PocketTTS {display}",
        "language": language,
        "engine": "PocketTTS Native",
        "quality": quality,
        "speakers": 4,
        "voice_cloning": True,
        "url": f"{POCKET_ONNX_REPO}/{bundle}/bundle.json",
        "native_pocket": True,
        "repo_url": f"{POCKET_ONNX_REPO}/{bundle}",
        "model_files": files,
        "pocket_bundle": bundle,
        # Saved conditioning states are checkpoint- and architecture-specific.
        "pocket_voice_bundle": bundle,
        "default_voice": default_voice,
        "lang": lang,
        "source": "Kyutai PocketTTS; ONNX conversion by KevinAHM",
        "license": "PocketTTS code: MIT; model weights: CC-BY-4.0; voice-bank licenses vary",
    } for bundle, language, display, lang, quality, default_voice in variants]
    english = next(model for model in models if model["pocket_bundle"] == "english_2026-04")
    english.update({
        "url": f"{POCKET_OPTIMIZED_REPO}/english_2026-04/bundle.json",
        "repo_url": f"{POCKET_OPTIMIZED_REPO}/english_2026-04",
        "name": "Pocket English",
        "quality": "Big / Big Fast / Big Very Fast / Small / Very small",
        "model_revision": POCKET_OPTIMIZED_REVISION + "+english-four-variants-v2",
        "big_standard": POCKET_BIG_STANDARD,
        "english_sizes": True,
        "replaces_catalog_ids": ["pocket-tts-native-int8"],
        "required_components": {"english_sizes": 3, "pocket_fastdec": 2},
        "model_files": [name for name in files if name != 'mimi_decoder_int8.onnx'],
        "model_files_sha256": json.loads((Path(__file__).resolve().parents[2]/'resources/pocket_fastdec/base-files.json').read_text(encoding='utf8')),
        "required_files": {**{f"onnx/{name}": 0 for name in files},
                           "small/small/config.json": 0,
                           "small/very-small/config.json": 0,
                           "small/small/model.safetensors": 66482920,
                           "small/very-small/model.safetensors": 46713080,
                           "small/small/tokenizer.model": 59339,
                           "small/very-small/tokenizer.model": 59339,
                           "voice-small.json": 0, "voice-very-small.json": 0,
                           "voice-big-standard.json": 0,
                           "voice-big-very-fast.json": 0,
                           **{f"fastdec-onnx/{name}": 0 for name in files},
                           "fastdec-onnx/mimi_decoder_int8.onnx": 8242065,
                           **{f"standard-onnx/{name}": asset["bytes"] for name, asset in POCKET_BIG_STANDARD["files"].items()},
                           "onnx/mimi_decoder_int8.onnx": 22616918},
        "source": "Kyutai PocketTTS; Big standard ONNX conversion by KevinAHM; Big Fast ONNX conversion by stephvax using VolgaGerm/PocketTTS.cpp; Small and Very small by Kyutai",
        "license": "Model weights and ONNX conversion: CC BY 4.0; PocketTTS.cpp and Kyutai Rust code: MIT. Starter voices: Alba and VCTK references CC BY 4.0; voice-zero/LibriVox, voice-donations and Estelle CC0; Giovanni, Lola, Juergen and Rafael CC BY 4.0 in Kyutai's repository. Cosette (Expresso) and Jean (EARS) CC BY-NC 4.0: noncommercial use only. Per-voice sources, attribution and licence links accompany the installed banks. Sonata additional banks retain their existing permissions.",
    })
    _spec = importlib.util.spec_from_file_location('_sonata_catalog_fastdec', Path(__file__).resolve().parents[2]/'libs/sonata_pocket_fastdec.py')
    _decoder = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_decoder)
    english['license'] += ' '+_decoder.TERMS
    models.extend((
        {
            "id": "pocket-tts-native-hindi-6l-2026-09-02-int8",
            "name": "PocketTTS Hindi 6-layer",
            "language": "Hindi",
            "engine": "PocketTTS Native",
            "quality": "Selective INT8",
            "speakers": 4,
            "voice_cloning": True,
            "url": f"{POCKET_HINDI_REPO}/bundle.json",
            "native_pocket": True,
            "repo_url": POCKET_HINDI_REPO,
            "model_files": files,
            "pocket_bundle": "hindi_6l_2026-09-02",
            "default_voice": "Hindi demo female (synthetic reference)",
            "lang": "hi-IN",
            "source": "Pocket TTS Hindi by Saryps Labs; ONNX conversion and validation by Saryps Labs, Jim Grimsby Jr., and Sonata Sherpa Voices",
            "license": "Model weights: CC BY 4.0; Pocket TTS and PocketTTS.cpp code: MIT; voice-bank licenses vary",
        },
        {
            "id": "pocket-tts-native-indonesian-6l-2026-09-10-int8",
            "name": "PocketTTS Indonesian 6-layer",
            "language": "Indonesian",
            "engine": "PocketTTS Native",
            "quality": "Distilled INT8",
            "speakers": 4,
            "voice_cloning": True,
            "url": f"{POCKET_INDONESIAN_REPO}/bundle.json",
            "native_pocket": True,
            "repo_url": POCKET_INDONESIAN_REPO,
            "model_files": files,
            "pocket_bundle": "indonesian_6l_2026-09-10",
            "default_voice": "Indonesian 19961910",
            "lang": "id-ID",
            "source": "Pocket TTS Indonesian by Eka Irawan; ONNX conversion and validation by Jim Grimsby Jr. and Sonata Sherpa Voices",
            "license": "Model weights: CC BY 4.0; Pocket TTS code: MIT; bundled upstream prompt recordings: CC0; voice-bank licenses vary",
        },
    ))
    for model in models:
        if model.get('english_sizes'):
            model['speakers'] = 6
        elif model['lang'].lower().startswith('hi'):
            model['speakers'] = 1
            model['license'] += '; optional catalog demonstrations are attributed synthetic Saryps Labs audio (CC BY 4.0), not original human prompts'
        elif model['lang'].lower().startswith('id'):
            model['speakers'] = 1
        elif not model['lang'].lower().startswith('id'):
            model['speakers'] = 1
    path = Path(__file__).resolve().parents[2]/'resources/pocket_models.json'
    assessed = json.loads(path.read_text(encoding='utf-8'))['models'] if path.is_file() else []
    if assessed:
        # Keep installed legacy profiles discoverable, but do not advertise old
        # 24-layer/obsolete checkpoints instead of the tested six-layer choices.
        # New checkpoint IDs prevent silently applying a new projection to an
        # old user's banks; future updates of these same IDs reconcile normally.
        models = [m for m in models if m.get('english_sizes')] + assessed
    mandarin = Path(__file__).resolve().parents[2]/'resources/pocket_mandarin.json'
    if mandarin.is_file():
        models.append(json.loads(mandarin.read_text(encoding='utf-8')))
    return models

KOKORO_V10 = [
'af_alloy','af_aoede','af_bella','af_heart','af_jessica','af_kore','af_nicole','af_nova','af_river','af_sarah','af_sky',
'am_adam','am_echo','am_eric','am_fenrir','am_liam','am_michael','am_onyx','am_puck','am_santa',
'bf_alice','bf_emma','bf_isabella','bf_lily','bm_daniel','bm_fable','bm_george','bm_lewis',
'ef_dora','em_alex','ff_siwis','hf_alpha','hf_beta','hm_omega','hm_psi','if_sara','im_nicola',
'jf_alpha','jf_gongitsune','jf_nezumi','jf_tebukuro','jm_kumo','pf_dora','pm_alex','pm_santa',
'zf_xiaobei','zf_xiaoni','zf_xiaoxiao','zf_xiaoyi','zm_yunjian','zm_yunxi','zm_yunxia','zm_yunyang'
]
KOKORO_V019 = ['af','af_bella','af_nicole','af_sarah','af_sky','am_adam','am_michael','bf_emma','bf_isabella','bm_george','bm_lewis']

KITTEN_SPEAKERS = [
    'expr-voice-2-m', 'expr-voice-2-f',
    'expr-voice-3-m', 'expr-voice-3-f',
    'expr-voice-4-m', 'expr-voice-4-f',
    'expr-voice-5-m', 'expr-voice-5-f',
]
# voices.bin preserves the row order from the upstream v0.8 voices.npz file.
KITTEN_V08_SPEAKERS = ['Jasper', 'Bella', 'Bruno', 'Luna', 'Hugo', 'Rosie', 'Leo', 'Kiki']

GLOWTTS_LANGUAGE_NAMES = {
    'be':'Belarusian','de':'German','en':'English','es':'Spanish',
    'fa':'Persian','fr':'French','it':'Italian','nl':'Dutch',
    'ru':'Russian','sv':'Swedish','sw':'Swahili','tr':'Turkish','uk':'Ukrainian',
}

def _glowtts_models():
    """Load the pinned Phoonnx GlowTTS catalog shipped with this add-on."""
    path = Path(__file__).with_name('glowtts_catalog.json')
    data = json.loads(path.read_text(encoding='utf-8'))
    models = []
    for voice_id, item in data.items():
        # Three legacy Coqui entries have no neural vocoder. They require
        # 60-iteration Griffin-Lim reconstruction (and librosa), which is not
        # suitable for responsive screen-reader speech.
        if not item.get('vocoder_url'):
            continue
        lang = str(item.get('lang') or 'und')
        base_lang = re.split(r'[-_]', lang)[0].casefold()
        short_name = voice_id.rsplit('/', 1)[-1].replace('-glow_tts', '')
        display = ' '.join(part.capitalize() for part in re.split(r'[-_]', short_name))
        models.append({
            'id': 'glowtts-' + re.sub(r'[^a-z0-9]+', '-', voice_id.casefold()).strip('-'),
            'name': f'GlowTTS {display}',
            'language': GLOWTTS_LANGUAGE_NAMES.get(base_lang, lang),
            'engine': 'GlowTTS',
            'quality': (
                'Larynx FP32' if voice_id.casefold().startswith('larynx/')
                else 'Coqui FP32'
            ),
            'speakers': 1,
            'glowtts_native': True,
            'voice_id': voice_id,
            'model_url': item['model_url'],
            'config_url': item['config_url'],
            'vocoder_url': item['vocoder_url'],
            'vocoder_config_url': item['vocoder_config_url'],
            'vocoder_type': item.get('vocoder_type', 'hifigan'),
            'vocoder_folder': item.get('vocoder_folder'),
            'lang': lang,
            'url': item['license_source'],
            'source': f"Phoonnx export: {item['license_source']}",
            'license': item.get('license_details') or (
                f"{item['license']}; see upstream model and vocoder notices"
                if item.get('license') not in (None, 'other')
                else 'See upstream model and vocoder notices'
            ),
        })
    return models

SUPERTONIC_SPEAKERS = [f'Speaker {i + 1}' for i in range(10)]
SUPERTONIC_LANGUAGES = {
    'en':'English', 'ko':'Korean', 'ja':'Japanese', 'ar':'Arabic',
    'bg':'Bulgarian', 'cs':'Czech', 'da':'Danish', 'de':'German',
    'el':'Greek', 'es':'Spanish', 'et':'Estonian', 'fi':'Finnish',
    'fr':'French', 'hi':'Hindi', 'hr':'Croatian', 'hu':'Hungarian',
    'id':'Indonesian', 'it':'Italian', 'lt':'Lithuanian', 'lv':'Latvian',
    'nl':'Dutch', 'pl':'Polish', 'pt':'Portuguese', 'ro':'Romanian',
    'ru':'Russian', 'sk':'Slovak', 'sl':'Slovenian', 'sv':'Swedish',
    'tr':'Turkish', 'uk':'Ukrainian', 'vi':'Vietnamese',
}
FASTPITCH_VCTK_SPEAKERS = [f'Speaker {i + 1}' for i in range(108)]

_kokoro11_spec = importlib.util.spec_from_file_location(
    'sonata_kokoro11_speakers',
    Path(__file__).resolve().parents[2] / 'libs/sonata_kokoro11_speakers.py',
)
_kokoro11 = importlib.util.module_from_spec(_kokoro11_spec)
_kokoro11_spec.loader.exec_module(_kokoro11)
KOKORO_V11 = _kokoro11.SPEAKERS

KOKORO_LANGUAGE_DEFS = {
    'en': {'name': 'English', 'lang': 'en-us', 'prefixes': ('af_', 'am_', 'bf_', 'bm_')},
    'zh': {'name': 'Chinese', 'lang': 'zh', 'prefixes': ('zf_', 'zm_')},
    'es': {'name': 'Spanish', 'lang': 'es', 'prefixes': ('ef_', 'em_')},
    'fr': {'name': 'French', 'lang': 'fr-fr', 'prefixes': ('ff_',)},
    'hi': {'name': 'Hindi', 'lang': 'hi', 'prefixes': ('hf_', 'hm_')},
    'it': {'name': 'Italian', 'lang': 'it', 'prefixes': ('if_', 'im_')},
    'ja': {'name': 'Japanese', 'lang': 'ja', 'prefixes': ('jf_', 'jm_')},
    'pt': {'name': 'Portuguese', 'lang': 'pt-br', 'prefixes': ('pf_', 'pm_')},
}

def _kokoro_language_packs(model_id, model_name, quality, url, model, speaker_names):
    """Return lightweight language profiles that all reference one model archive."""
    packs=[]
    for code, info in KOKORO_LANGUAGE_DEFS.items():
        selected=[(i, name) for i, name in enumerate(speaker_names) if name.startswith(info['prefixes'])]
        if not selected:
            continue
        packs.append({
            'id': f'{model_id}-{code}',
            'shared_model_id': model_id,
            'name': f'{model_name} {info["name"]}',
            'language': info['name'],
            'engine': 'Kokoro',
            'quality': quality,
            'speakers': len(selected),
            'url': url,
            'model': model,
            'speaker_names': [name for _, name in selected],
            'speaker_ids': [speaker_id for speaker_id, _ in selected],
            'lang': info['lang'],
            'profile_only': True,
        })
    return packs

def _phoonnx_frontend_models():
    base='https://huggingface.co/OpenVoiceOS'
    common={'language':'Portuguese (Portugal)','engine':'Kokoro','quality':'European Portuguese','speakers':1,'phoonnx_native':True,'shared_model_id':'tuga-kokoro-pt','phoneme_type':'tugaphone','alphabet':'ipa','lang':'pt-PT-x-lisbon','url':'https://huggingface.co/OpenVoiceOS-Model-Exports/styletts2-pt_pt_x_lisbon-tuga_kokoro-tugaphone','source':'Phoonnx and Tuga Kokoro','license':'Phoonnx Apache-2.0; see upstream model card'}
    import importlib.util
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/tuga_profile.py'
    spec=importlib.util.spec_from_file_location('_sonata_tuga_catalog',path)
    tuga=importlib.util.module_from_spec(spec);spec.loader.exec_module(tuga)
    result=tuga.offers(common)
    stress_base='https://huggingface.co/TigreGotico/stressonnx-models/resolve/b8ba7afdb78534afa1a7f4794b98d019c3866aef/ru'
    stress_files=('accentor.onnx','embedding.npy','ngram_dict.txt.gz','exceptions.txt.gz','skip_stress_words.txt.gz','skip_yo_words.txt.gz','meta.json')
    vosk_exports = (
        ('irina', 'https://huggingface.co/OpenVoiceOS-Model-Exports/vits-ru_ru-irina-vosk', '4781b8cb61d96552b2f7b684397fa2018aae4b70'),
        ('natasha', 'https://huggingface.co/OpenVoiceOS-Model-Exports/vits-ru_ru-natasha-vosk', 'd0afcfd30fe0ef0857356ad65b3980e5e72d3a71'),
        ('tamara', 'https://huggingface.co/OpenVoiceOS-Model-Exports/vits-ru_ru-tamara-vosk', '9a43ee9465612f37b77041c60770b84ac84942e1'),
    )
    for name, repo, revision in vosk_exports:
        root = f'{repo}/resolve/{revision}'
        result.append({'id':'phoonnx-vosk-'+name,'name':'Vosk '+name.title(),'language':'Russian','engine':'Vosk','quality':'VITS FP32','speakers':1,'phoonnx_native':True,'shared_model_id':'vosk-'+name,'model_url':root+'/model.onnx','config_url':root+'/config.json','dictionary_url':root+'/dictionary','stress_urls':{file:stress_base+'/'+file for file in stress_files},'phoneme_type':'vosk','alphabet':'vosk','lang':'ru-RU','url':repo,'source':'Phoonnx, alphacep Vosk TTS, and Silero stress','license':'Phoonnx and stressonnx Apache-2.0; Silero stress MIT; see upstream model cards'})
    unicode_voices=(
        ('oc_miro','Occitan Miro','Occitan','oc-FR','miro_oc',True),
        ('oc_dii','Occitan Dii','Occitan','oc-FR','dii_oc',True),
        ('an_miro','Aragonese Miro','Aragonese','an-ES','miro_an',True),
        ('an_dii','Aragonese Dii','Aragonese','an-ES','dii_an',True),
        ('ast_miro','Asturian Miro','Asturian','ast','miro_ast',True),
        ('ast_dii','Asturian Dii','Asturian','ast','dii_ast',True),
        ('gl-ES_miro','Galician Miro','Galician','gl-ES','miro_gl-ES',True),
        ('pt-PT_miro','Portuguese Miro Unicode','Portuguese (Portugal)','pt-PT','miro_pt-PT',True),
        ('fy-NL_miro','West Frisian Miro','West Frisian','fy-NL','miro_fy-NL',False),
        ('fy-NL_dii','West Frisian Dii','West Frisian','fy-NL','dii_fy-NL',False),
    )
    for repo_slug,name,language,lang,file_slug,lowercase_text in unicode_voices:
        repo='phoonnx_'+repo_slug+'_unicode'
        root=base+'/'+repo+'/resolve/main/'+file_slug
        result.append({'id':'phoonnx-'+repo_slug.replace('_','-')+'-unicode','name':name,'language':language,'engine':'Phoonnx','quality':'VITS Unicode FP32','speakers':1,'phoonnx_native':True,'shared_model_id':repo,'model_url':root+'.onnx','config_url':root+'.json','phoneme_type':'unicode','alphabet':'unicode','lang':lang,'lowercase_text':lowercase_text,'url':base+'/'+repo,'source':'Phoonnx and TigreGotico Lda','license':'CC BY-NC-ND 4.0; noncommercial use only; attribution required; see upstream model card'})
    frontend_voices=(
        ('ca_miro_espeak','Catalan Miro eSpeak','Catalan','ca','miro_ca','espeak','ipa'),
        ('eu-ES_miro_espeak','Basque Miro','Basque','eu-ES','miro_eu-ES','espeak','ipa'),
        ('eu-ES_dii_espeak','Basque Dii','Basque','eu-ES','dii_eu-ES','espeak','ipa'),
        ('ar_miro_espeak_V2','Arabic Miro V2','Arabic','ar','miro_ar','espeak','ipa'),
        ('ar_dii_espeak','Arabic Dii','Arabic','ar','dii_ar','espeak','ipa'),
        ('sv-SE_miro_espeak','Swedish Miro','Swedish','sv-SE','miro_sv-SE','espeak','ipa'),
        ('da-DK_miro_espeak','Danish Miro','Danish','da-DK','miro_da-DK','espeak','ipa'),
        ('es-ES_dii_espeak','Spanish Dii','Spanish (Spain)','es-ES','dii_es-ES','espeak','ipa'),
        ('es-CO_miro_espeak','Colombian Spanish Miro','Spanish (Colombia)','es-CO','miro_es-CO','espeak','ipa'),
        ('es-CO_dii_espeak','Colombian Spanish Dii','Spanish (Colombia)','es-CO','dii_es-CO','espeak','ipa'),
        ('pt-PT_dii_tugaphone','Portuguese Dii Tugaphone','Portuguese (Portugal)','pt-PT','dii_pt-PT','tugaphone','ipa'),
    )
    colombian_sources = {
        'es-CO_dii_espeak': ('460347dabc4d572f750ef27aba150379e9c926c9',
                             '9e00825f52cd0861efff73edbfc169a7f15d21ccd70d0d0c52dbef5b8a87d96e'),
        'es-CO_miro_espeak': ('0e2f90678e621be72725b206cff14a5512b174c3',
                              '08b8c319ba49e8d987f6fca57005fcbba893a67c783cc609bb687bc1adff005c'),
    }
    for repo_slug,name,language,lang,file_slug,phoneme_type,alphabet in frontend_voices:
        repo='phoonnx_'+repo_slug
        root=base+'/'+repo+'/resolve/main/'+file_slug
        source_page=base+'/'+repo
        license_text = 'CC BY-NC-ND 4.0; noncommercial use only; attribution required; see upstream model card'
        checksums = {}
        if repo_slug in colombian_sources:
            revision, model_sha = colombian_sources[repo_slug]
            root = f'{base}/{repo}/resolve/{revision}/{file_slug}'
            source_page = f'{base}/{repo}/blob/{revision}/README.md'
            license_text = 'CC BY-NC-ND 4.0; credit TigreGotico Lda; see the publisher’s terms for noncommercial use and no derivatives'
            checksums = {'model_sha256': model_sha,
                         'model_config_sha256': '27ac1f2a2abf79c9d62811c64085366243abd1237ed60665e08a64acf3626fb5'}
        if repo_slug == 'pt-PT_dii_tugaphone':
            # Preserve the original voice; upstream main now holds an unfinished retrain.
            pinned='https://huggingface.co/Phoonnx/'+repo
            revision='8457bf5a81586f3d71f3b8d6123b454828dda117'
            root=pinned+'/resolve/'+revision+'/'+file_slug
            source_page=pinned+'/blob/'+revision+'/README.md'
        result.append({'id':'phoonnx-'+repo_slug.replace('_','-'),'name':name,'language':language,'engine':'Phoonnx','quality':'VITS FP32','speakers':1,'phoonnx_native':True,'shared_model_id':repo,'model_url':root+'.onnx','config_url':root+'.json','phoneme_type':phoneme_type,'alphabet':alphabet,'lang':lang,'url':source_page,'source':'Phoonnx and TigreGotico Lda','license':license_text,**checksums})
    return result

def _sanotts_models():
    # Runtime code is MIT. The distilled voice packages originate in Piper's
    # MIT repository, whose individual model cards identify their datasets.
    license_text = "MIT; see the upstream Piper model card for dataset terms"
    source = "sanoTTS by Ampixa; distilled from Piper voices"
    specs = (
        # id suffix, display name, locale label, locale id, alias, package, quality
        ("amy-1p1m", "Amy", "English (United States)", "en-us", "amy-1p1m", "amy-en-1p1m", "Compact 1.1M"),
        ("amy-1p46m", "Amy", "English (United States)", "en-us", "amy", "amy-en-1p46m", "Standard 1.46M"),
        ("amy-1p8m", "Amy", "English (United States)", "en-us", "amy-1p8m", "amy-en-1p8m", "Large 1.8M"),
        ("hfc-1p8m", "HFC", "English (United States)", "en-us", "hfc", "hfc-en-1p8m", "Large 1.8M"),
        ("kristin-1p4m", "Kristin", "English (United States)", "en-us", "kristin", "kristin-en-1p4m", "Standard 1.4M"),
        ("vi-vais1000-1p46m", "Vais1000", "Vietnamese", "vi-vn", "vi", "vi-vais1000-1p46m", "Standard 1.46M"),
        ("id-newstts-1p46m", "NewsTTS", "Indonesian", "id-id", "id", "id-newstts-1p46m", "Standard 1.46M"),
        ("ar-kareem-1p57m", "Kareem", "Arabic (Jordan)", "ar-jo", "ar", "ar-kareem-1p57m", "Standard 1.57M"),
        ("cs-jirka-1p57m", "Jirka", "Czech", "cs-cz", "cs", "cs-jirka-1p57m", "Standard 1.57M"),
        ("cs-jirka-0p51m", "Jirka", "Czech", "cs-cz", "cs-tiny", "cs-jirka-0p51m", "Tiny 0.51M"),
        ("de-thorsten-1p57m", "Thorsten", "German (Germany)", "de-de", "de", "de-thorsten-1p57m", "Standard 1.57M"),
        ("de-thorsten-0p51m", "Thorsten", "German (Germany)", "de-de", "de-tiny", "de-thorsten-0p51m", "Tiny 0.51M"),
        ("es-davefx-1p56m", "DaveFX", "Spanish (Spain)", "es-es", "es", "es-davefx-1p56m", "Standard 1.56M"),
        ("es-davefx-0p51m", "DaveFX", "Spanish (Spain)", "es-es", "es-tiny", "es-davefx-0p51m", "Tiny 0.51M"),
        ("fr-siwis-1p57m", "Siwis", "French (France)", "fr-fr", "fr", "fr-siwis-1p57m", "Standard 1.57M"),
        ("it-serena-1p57m", "Serena", "Italian (Italy)", "it-it", "it", "it-serena-1p57m", "Standard 1.57M"),
        ("it-serena-0p51m", "Serena", "Italian (Italy)", "it-it", "it-tiny", "it-serena-0p51m", "Tiny 0.51M"),
        ("pt-cadu-1p57m", "Cadu", "Portuguese (Brazil)", "pt-br", "pt", "pt-cadu-1p57m", "Standard 1.57M"),
        ("pt-cadu-0p51m", "Cadu", "Portuguese (Brazil)", "pt-br", "pt-tiny", "pt-cadu-0p51m", "Tiny 0.51M"),
        ("ro-mihai-1p57m", "Mihai", "Romanian", "ro-ro", "ro", "ro-mihai-1p57m", "Standard 1.57M"),
        ("ro-mihai-0p51m", "Mihai", "Romanian", "ro-ro", "ro-tiny", "ro-mihai-0p51m", "Tiny 0.51M"),
        ("ru-irina-1p57m", "Irina", "Russian", "ru-ru", "ru", "ru-irina-1p57m", "Standard 1.57M"),
        ("ru-irina-0p51m", "Irina", "Russian", "ru-ru", "ru-tiny", "ru-irina-0p51m", "Tiny 0.51M"),
        ("tr-dfki-1p56m", "DFKI", "Turkish", "tr-tr", "tr", "tr-dfki-1p56m", "Standard 1.56M"),
        ("tr-dfki-0p51m", "DFKI", "Turkish", "tr-tr", "tr-tiny", "tr-dfki-0p51m", "Tiny 0.51M"),
        ("zh-xiaoya-1p55m", "Xiaoya", "Chinese (China)", "zh-cn", "zh", "zh-xiaoya-1p55m", "Standard 1.55M"),
    )
    models = []
    for suffix, name, language, lang, alias, package, quality in specs:
        models.append({
            "id": "sanotts-" + suffix,
            "name": "sanoTTS " + name,
            "language": language,
            "engine": "sanoTTS",
            "quality": quality,
            "speakers": 1,
            "sanotts_native": True,
            "sano_voice": alias,
            "archive_url": SANOTTS_VOICE_RELEASE + "/" + package + ".tar.gz",
            "url": "https://github.com/Ampixa/sanoTTS",
            "lang": lang,
            "source": source,
            "license": license_text,
        })
        if alias not in {"amy-1p1m", "amy", "amy-1p8m", "hfc", "kristin", "vi", "id"}:
            models[-1]["hf_package"] = package
            models[-1]["archive_url"] = (
                "https://huggingface.co/ampixa/sanoTTS/tree/main/" + package
            )
    for suffix, name, alias, archive, quality in (
        ("heart-nano", "Heart Nano", "heart-nano", "heartnano-e13b", "Nano 0.29M"),
        ("heart", "Heart", "heart", "heart-r227f32", "Standard 2.27M"),
    ):
        models.append({
            "id": "sanotts-" + suffix,
            "name": "sanoTTS " + name,
            "language": "English (United States)",
            "engine": "sanoTTS",
            "quality": quality,
            "speakers": 1,
            "sanotts_native": True,
            "sano_voice": alias,
            "sano_runtime": "nano",
            "archive_url": SANOTTS_NANO_RELEASE + "/" + archive + ".tar.gz",
            "url": "https://github.com/Ampixa/sanoTTS",
            "lang": "en-us",
            "source": "sanoTTS Heart voice by Ampixa",
            "license": "MIT; see the upstream sanoTTS model documentation",
        })
    path = Path(__file__).resolve().parents[2] / 'synthDrivers/sonata_sherpa/arbo_mcu_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_arbo_catalog', path)
    contract = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(contract)
    models.extend(contract.catalog_entries())
    return models


def _steer_model():
    # Read the pure shared contract without importing/initializing a synth.
    path = Path(__file__).resolve().parents[2] / "synthDrivers/sonata_sherpa/steer_profile.py"
    spec = importlib.util.spec_from_file_location("sonata_steer_catalog_profile", path)
    profile = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _noa_model():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/noa_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_noa_catalog_profile',path)
    profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _phonon_model():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/phonon_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_phonon_catalog_profile',path)
    profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _phonon_public_models():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/phonon_public_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_public_phonon_catalog',path)
    profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
    return [item for key in profile.KEYS if (item:=profile.catalog_entry(key)) is not None]


def _leokani_model(model_id='leokani-7m-en-int8'):
    path = Path(__file__).resolve().parents[2] / 'synthDrivers/sonata_sherpa/leokani_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_leokani_catalog_profile', path)
    profile = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(profile)
    return profile.catalog_entry(model_id)


def _kale_model():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/kale_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_kale_catalog_profile',path)
    profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _pawp_model():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/pawp_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_pawp_catalog_profile',path)
    profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _ovoz_model():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/ovoz_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_ovoz_catalog_profile',path)
    profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _tiny_swara_model():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/tiny_swara_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_tiny_swara_catalog',path)
    profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _kale_tiny_model():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/kale_tiny_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_kale_tiny_catalog_profile',path)
    profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _kokoro_streaming_model():
    path = Path(__file__).resolve().parents[2] / 'synthDrivers/sonata_sherpa/kokoro_streaming_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_kokoro_stream_catalog', path)
    profile = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _ghana_twi_model():
    path = Path(__file__).resolve().parents[2] / 'synthDrivers/sonata_sherpa/ghana_twi_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_ghana_twi_catalog', path)
    profile = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _ema_lightning_model():
    path = Path(__file__).resolve().parents[2] / 'synthDrivers/sonata_sherpa/ema_lightning_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_ema_catalog_profile', path)
    profile = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(profile)
    return profile.catalog_entry()


def _vifasttts_model(model_id="vifasttts-ngochuyen-small-vi"):
    path = Path(__file__).resolve().parents[2] / 'synthDrivers/sonata_sherpa/vifasttts_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_vifasttts_catalog_profile', path)
    profile = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(profile)
    return profile.catalog_entry(model_id)


NATIVE_MODELS = [
 # Pure model contract: discovery never loads a native library or model.
 _noa_model(),
 _vifasttts_model(),
 _vifasttts_model("vifasttts-ngochuyen-base-vi"),
 _ema_lightning_model(),
 _leokani_model(),
 _leokani_model('leokani-7m-pono-en-fp32'),
 _leokani_model('leokani-4p5m-dala-en-int8'),
 _ghana_twi_model(),
 _phonon_model(),
 _steer_model(),
 {'id':'kokoro-paradis-8m-fr','name':'Paradis 8M French','language':'French (France)',
  'engine':'Kokoro','quality':'8M fixed voice, FP32 and INT8 variants','speakers':1,
  'speaker_names':['ff_siwis'],'paradis_native':True,'lang':'fr-fr',
  'model_revision':'paradis-ema-3815937c-both-v1',
  'required_components':{'paradis_variants':'fp32-int8-v1'},
  'required_files':{'voice-fp32.json':0,'voice-int8.json':0,'fp32/text.onnx':12381548,
   'fp32/prosody.onnx':4541948,'fp32/decoder.onnx':15895900,'fp32/manifest.json':3164,
   'fp32/vocab.json':1375,'int8/text.onnx':3363142,'int8/prosody.onnx':1243464,
   'int8/decoder.onnx':4580046,'int8/manifest.json':3604,'int8/vocab.json':1375},
  'url':'https://huggingface.co/IvannP/Paradis-TTS',
  'source':'IvannP Paradis-TTS; distilled from hexgrad Kokoro ff_siwis using Paradee',
  'license':'Code and distilled weights: Apache-2.0. SIWIS voice provenance: CC BY4.0 (Yamagishi, Honnet, Garner, Lazaridis, 2017). eSpeak pronunciation tools: GPL-3.0-or-later. No speaker endorsement implied.'},
 {'id':'kokoro-paradee-8m-en-int8','name':'Paradee 8M English','language':'English (United States and Britain)','engine':'Kokoro','quality':'8M INT8 four voices, native Misaki','speakers':4,'speaker_names':['af_heart','bf_isabella','am_puck','bm_fable'],'speaker_accents':['us','gb','us','gb'],'kokoro_misaki_native':True,'fixed_voice':True,'voice_input':True,
  'model_url':'https://huggingface.co/sahilmahendrakar/Paradee-8M-v1.2/resolve/ed2934d4df8a4fd891e29584c5e1104649409765/onnx/paradee_int8.onnx','model_sha256':'a6989796692ac173597e15d405c971989202d5c73cfad65f22e90bd7b6c97da1','model_min_bytes':8*1024*1024,
  'config_url':'https://huggingface.co/sahilmahendrakar/Paradee-8M-v1.2/resolve/ed2934d4df8a4fd891e29584c5e1104649409765/config.json','config_sha256':'002535cf8dd08a434cdddb13372da8a7b4844152bdf9b5b4e7342e12ec30bcfb',
  'model_revision':'paradee-1.2-ed2934d4','url':'https://huggingface.co/sahilmahendrakar/Paradee-8M-v1.2','lang':'en-us',
  'source':'Paradee by Sahil Mahendrakar, distilled from Kokoro-82M; official four-voice INT8 ONNX export; American/British native MisakiSharp frontend integrated by Sonata Sherpa Voices','license':'Apache-2.0'},
 {'id':'kokoro-7m-distill-en-fp32','name':'Kokoro 7M Distill English','language':'English (United States)','engine':'Kokoro','quality':'7M FP32 native Misaki','speakers':1,'speaker_names':['af_msa'],'kokoro_misaki_native':True,
  'model_url':'https://huggingface.co/oddadmix/Kokoro-7M-Distill-ONNX/resolve/d1c241e8db5095453e51c504e6eb4dd1c2217f04/onnx/model.onnx','model_sha256':'39949DA87F00C1DD00FD93D36AEFA2BC53E7D8E55D2DD782DAAA2591C897554B',
  'voice_url':'https://huggingface.co/oddadmix/Kokoro-7M-Distill-ONNX/resolve/d1c241e8db5095453e51c504e6eb4dd1c2217f04/voices/af_msa.bin','voice_sha256':'129D447A7C9BDCE1D5B6CB5ECB789BBFD9F427B7775131A97DFA5638583B3B92',
  'config_url':'https://huggingface.co/oddadmix/Kokoro-7M-Distill-ONNX/resolve/d1c241e8db5095453e51c504e6eb4dd1c2217f04/config.json','config_sha256':'4E203206481813C0D3CB9E1B8C308D54C10F9E416DD6931036DEB2C7E03B241E',
  'model_revision':'oddadmix-d1c241e8','url':'https://huggingface.co/oddadmix/Kokoro-7M-Distill-ONNX','lang':'en-us',
  'source':'Kokoro-7M-Distill and official FP32 ONNX export by oddadmix; native MisakiSharp frontend integrated by Sonata Sherpa Voices','license':'Apache-2.0'},
 {'id':'ito-english-female-v3','name':'Ito English Female','language':'English','engine':'Ito','quality':'4.4M INT8 streaming','speakers':1,'ito_native':True,'ito_filename':'ito_female_esp32s3.bin','sha256':'C6A2CAC62F5394A9767FBCFBB727A2991D1271609729FD465B915CDAB3058C24','url':'https://huggingface.co/lokutor-ai/ito-tts-v3','source':'Lokutor AI Ito','license':'CC BY-NC-SA 4.0 plus upstream additional terms; noncommercial use only; gated download and terms acceptance required'},
 {'id':'ito-english-male-v3','name':'Ito English Male','language':'English','engine':'Ito','quality':'4.4M INT8 streaming','speakers':1,'ito_native':True,'ito_filename':'ito_male_esp32s3.bin','sha256':'265FAE988082444A90297A13FFE523A20953A3DD9A8A60E7C3CFE62759B9B2D7','url':'https://huggingface.co/lokutor-ai/ito-tts-v3','source':'Lokutor AI Ito','license':'CC BY-NC-SA 4.0 plus upstream additional terms; noncommercial use only; gated download and terms acceptance required'},
 *_sanotts_models(),
 {'id':'nabra-82m-ar-v0_1-fp32','name':'Nabra 82M Arabic','language':'Arabic (Modern Standard)','engine':'Kokoro','quality':'FP32','speakers':1,'nabra_native':True,
  'model_url':'https://huggingface.co/marwanelamami/Nabra-82M-v0.1-ONNX/resolve/main/nabra_fp32.onnx?download=true',
  'vocab_url':'https://huggingface.co/marwanelamami/Nabra-82M-v0.1-ONNX/resolve/main/vocab.json?download=true',
  'voice_url':'https://huggingface.co/marwanelamami/Nabra-82M-v0.1-ONNX/resolve/main/voices_af_msa.pt?download=true',
  'url':'https://huggingface.co/marwanelamami/Nabra-82M-v0.1-ONNX','lang':'ar',
  'source':'Hugging Face: oddadmix/Nabra-82M-v0.1; ONNX export by marwanelamami','license':'Apache-2.0'},
 {'id':'nabra-7m-distill-ar-fp32','name':'Nabra 7M Distill Arabic','language':'Arabic (Modern Standard)','engine':'Kokoro','quality':'Ultralight FP32','speakers':1,'nabra_native':True,
  'model_url':'https://huggingface.co/oddadmix/Nabra-7M-Distill-ONNX/resolve/bbac0f1e6b001bfae89871be366a4b000180deb2/onnx/model.onnx','model_sha256':'08C1DF048F2DECBFF3F86DC8E625E10FF3C8D5F66DFC97881C6974272F41CA5E','model_filename':'model.onnx','model_min_bytes':30000000,
  'vocab_url':'https://huggingface.co/oddadmix/Nabra-7M-Distill-ONNX/resolve/bbac0f1e6b001bfae89871be366a4b000180deb2/config.json','vocab_sha256':'4E203206481813C0D3CB9E1B8C308D54C10F9E416DD6931036DEB2C7E03B241E','vocab_filename':'config.json',
  'voice_url':'https://huggingface.co/oddadmix/Nabra-7M-Distill-ONNX/resolve/bbac0f1e6b001bfae89871be366a4b000180deb2/voices/af_msa.bin','voice_sha256':'129D447A7C9BDCE1D5B6CB5ECB789BBFD9F427B7775131A97DFA5638583B3B92','voice_filename':'af_msa.bin',
  'model_revision':'oddadmix-bbac0f1e','url':'https://huggingface.co/oddadmix/Nabra-7M-Distill-ONNX','lang':'ar',
  'source':'Nabra-7M-Distill and official FP32 ONNX export by oddadmix','license':'Apache-2.0'},
 {'id':'nabra-82m-arabic-int8','name':'Nabra 82M Arabic','language':'Arabic (Modern Standard)','engine':'Kokoro','quality':'Compact INT8','speakers':1,'nabra_sherpa':True,
  'url':f'{PIPER_PREFIX}/nabra-82m-arabic-int8.tar.bz2','model':'model.int8.onnx','lang':'ar',
  'source':'Nabra-82M by oddadmix; sherpa-onnx package by marwanelamami','license':'Apache-2.0'},
 {'id':'mixer-tts-ar-vocos','name':'Arabic Mixer-TTS','language':'Arabic','engine':'Mixer-TTS','quality':'Standard / Lightweight','speakers':4,'speaker_names':['Speaker 1','Speaker 2','Speaker 3','Speaker 4'],'mixer_tts_native':True,
  'url':'https://huggingface.co/nipponjo/tts-arabic-onnx','lang':'ar','source':'Hugging Face: nipponjo/tts-arabic-onnx; Mixer-TTS by NVIDIA NeMo contributors','license':'Model and Arabic frontend include noncommercial components; see upstream notices',
  'vocoder_url':'https://huggingface.co/nipponjo/tts-arabic-onnx/resolve/main/vocos22.onnx?download=true','vocoder_folder':'tts-arabic-vocos22',
  'variants':[
   {'id':'standard','name':'Standard (Mixer 128)','model_url':'https://huggingface.co/nipponjo/tts-arabic-onnx/resolve/main/mixer128.onnx?download=true'},
   {'id':'lightweight','name':'Lightweight (Mixer 80)','model_url':'https://huggingface.co/nipponjo/tts-arabic-onnx/resolve/main/mixer80.onnx?download=true'},
  ]},
 {'id':'matcha-cat-multispeaker-wavenext','name':'Catalan Matcha Multispeaker','language':'Catalan','engine':'Matcha','quality':'Fused WaveNeXt FP32','speakers':47,'speaker_names':[f'Speaker {index}' for index in range(1,48)],'matcha_fused_native':True,
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-ca-multispeaker_wavenext-espeak/resolve/b74da5013cec26a105eec1df65b1139d23a7fad2/model.onnx',
  'config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-ca-multispeaker_wavenext-espeak/resolve/b74da5013cec26a105eec1df65b1139d23a7fad2/config.json',
  'url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-ca-multispeaker_wavenext-espeak','lang':'ca','source':'OpenVoiceOS Model Exports; original model by projecte-aina/matxa-tts-cat-multispeaker','license':'GPL-3.0'},
 {'id':'matcha-cat-central-graphemes-v2','name':'Catalan Matcha Central','language':'Catalan','engine':'Matcha','quality':'Fused grapheme FP32','speakers':80,'speaker_names':[f'Speaker {index}' for index in range(1,81)],'matcha_fused_native':True,'phoneme_type':'graphemes',
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-ca-central-v2-graphemes/resolve/405fa05ecf91af3684229f87e77e981a53b7b9b2/model.onnx',
  'config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-ca-central-v2-graphemes/resolve/405fa05ecf91af3684229f87e77e981a53b7b9b2/config.json',
  'url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-ca-central-v2-graphemes','lang':'ca','source':'OpenVoiceOS Model Exports; original model by BSC-LT/matxa-tts-v2-ca-central-graphemes','license':'Export: GPL-3.0-only; see upstream model card'},
 {'id':'matcha-gl-icia','name':'Galician Matcha Icia','language':'Galician','engine':'Matcha','quality':'Phoneme FP32','speakers':1,'matcha_fused_native':True,'phoneme_type':'cotovia',
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_phonemes-cotovia/resolve/64948a1b5436347f5981c4f3445c618f330b4a3d/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_phonemes-cotovia/resolve/64948a1b5436347f5981c4f3445c618f330b4a3d/config.json','url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_phonemes-cotovia','lang':'gl-ES','source':'OpenVoiceOS Model Exports; original voice by Proxecto Nos','license':'See upstream model repository'},
 {'id':'matcha-gl-icia-extended','name':'Galician Matcha Icia Extended','language':'Galician','engine':'Matcha','quality':'Extended phoneme FP32','speakers':1,'matcha_fused_native':True,'phoneme_type':'cotovia',
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_extended_phonemes-cotovia/resolve/f07ba35eea33f5a795ce3e0678d0bfb9921b7dfa/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_extended_phonemes-cotovia/resolve/f07ba35eea33f5a795ce3e0678d0bfb9921b7dfa/config.json','url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_extended_phonemes-cotovia','lang':'gl-ES','source':'OpenVoiceOS Model Exports; original voice by Proxecto Nos','license':'See upstream model repository'},
 {'id':'matcha-gl-icia-ljspeech','name':'Galician Matcha Icia LJSpeech','language':'Galician','engine':'Matcha','quality':'Phoneme LJSpeech FP32','speakers':1,'matcha_fused_native':True,'phoneme_type':'cotovia',
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_phonemes_ljspeech-cotovia/resolve/28950eafa9dd3cd077085f47609bba20a2c54aa1/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_phonemes_ljspeech-cotovia/resolve/28950eafa9dd3cd077085f47609bba20a2c54aa1/config.json','url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_phonemes_ljspeech-cotovia','lang':'gl-ES','source':'OpenVoiceOS Model Exports; original voice by Proxecto Nos','license':'See upstream model repository'},
 {'id':'matcha-gl-icia-extended-ljspeech','name':'Galician Matcha Icia Extended LJSpeech','language':'Galician','engine':'Matcha','quality':'Extended phoneme LJSpeech FP32','speakers':1,'matcha_fused_native':True,'phoneme_type':'cotovia',
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_extended_phonemes_ljspeech-cotovia/resolve/01c41a294774f1cda4cdc522e89e81938d0f5dfa/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_extended_phonemes_ljspeech-cotovia/resolve/01c41a294774f1cda4cdc522e89e81938d0f5dfa/config.json','url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-icia_extended_phonemes_ljspeech-cotovia','lang':'gl-ES','source':'OpenVoiceOS Model Exports; original voice by Proxecto Nos','license':'See upstream model repository'},
 {'id':'matcha-gl-brais','name':'Galician Matcha Brais','language':'Galician','engine':'Matcha','quality':'Grapheme FP32','speakers':1,'matcha_fused_native':True,'phoneme_type':'graphemes',
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-brais-graphemes/resolve/76849c8b2b92a87f7a0a9a0e22e7a4253fc9a42b/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-brais-graphemes/resolve/76849c8b2b92a87f7a0a9a0e22e7a4253fc9a42b/config.json','url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-brais-graphemes','lang':'gl-ES','source':'OpenVoiceOS Model Exports; original voice by Proxecto Nos','license':'See upstream model repository'},
 {'id':'matcha-gl-celtia','name':'Galician Matcha Celtia','language':'Galician','engine':'Matcha','quality':'Grapheme FP32','speakers':1,'matcha_fused_native':True,'phoneme_type':'graphemes',
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-celtia-graphemes/resolve/abd231af7b6f3dc86216e7049d5ae9d3b6ab2e30/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-celtia-graphemes/resolve/abd231af7b6f3dc86216e7049d5ae9d3b6ab2e30/config.json','url':'https://huggingface.co/OpenVoiceOS-Model-Exports/matcha-gl_es-celtia-graphemes','lang':'gl-ES','source':'OpenVoiceOS Model Exports; original voice by Proxecto Nos','license':'See upstream model repository'},
 {'id':'fastpitch-ljspeech-en-us','name':'FastPitch LJSpeech','language':'English (United States)','engine':'FastPitch','quality':'Standard / Speedy','speakers':1,'fastpitch_native':True,
  'url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-en_us-ljspeech-gruut','lang':'en-us','source':'OpenVoiceOS Model Exports; original models by Coqui','license':'Apache-2.0',
  'variants':[
   {'id':'standard','name':'Standard','model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-en_us-ljspeech-gruut/resolve/857b16e8c6309eaea6ac7b0501f73fd64d385224/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-en_us-ljspeech-gruut/resolve/857b16e8c6309eaea6ac7b0501f73fd64d385224/config.json','vocoder_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/hifigan-en_us-ljspeech-v2/resolve/b0ea6ad595018aa3003c89eb6840346f783f28b8/model.onnx','vocoder_config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/hifigan-en_us-ljspeech-v2/resolve/b0ea6ad595018aa3003c89eb6840346f783f28b8/vocoder.json','vocoder_folder':'coqui-ljspeech-hifigan-v2'},
   {'id':'speedy','name':'Speedy','model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-en_us-ljspeech_speedyspeech-gruut/resolve/7675c8062dbdc76f29011f4bcf9463c45cc7865c/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-en_us-ljspeech_speedyspeech-gruut/resolve/7675c8062dbdc76f29011f4bcf9463c45cc7865c/config.json','vocoder_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/vocos-multi-alvocat-22khz/resolve/fa91e904074f4412a09a689fce2893dc371c2363/model.onnx','vocoder_config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/vocos-multi-alvocat-22khz/resolve/fa91e904074f4412a09a689fce2893dc371c2363/vocoder.json','vocoder_folder':'vocos-mel-22khz-univ','minimum_tokens':13},
  ]},
 {'id':'fastpitch-vctk-en-us','name':'FastPitch VCTK','language':'English (United Kingdom)','engine':'FastPitch','quality':'Standard','speakers':108,'speaker_names':FASTPITCH_VCTK_SPEAKERS,'fastpitch_native':True,
  'url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-en_us-vctk-gruut','lang':'en-gb','source':'OpenVoiceOS Model Exports; original model by Coqui','license':'CC BY-NC-ND 4.0; noncommercial use only',
  'variants':[
   {'id':'standard','name':'Standard','model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-en_us-vctk-gruut/resolve/eaf8b6e084160f35aa554202b362e8ff81756073/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-en_us-vctk-gruut/resolve/eaf8b6e084160f35aa554202b362e8ff81756073/config.json','vocoder_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/vocos-multi-alvocat-22khz/resolve/fa91e904074f4412a09a689fce2893dc371c2363/model.onnx','vocoder_config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/vocos-multi-alvocat-22khz/resolve/fa91e904074f4412a09a689fce2893dc371c2363/vocoder.json','vocoder_folder':'vocos-mel-22khz-univ'},
  ]},
 {'id':'fastpitch-arabic-ar','name':'Arabic FastPitch','language':'Arabic','engine':'FastPitch','quality':'Standard','speakers':4,'speaker_names':['Speaker 1','Speaker 2','Speaker 3','Speaker 4'],'fastpitch_native':True,
  'url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-ar-nipponjo-mantoq','lang':'ar','source':'OpenVoiceOS Model Exports; original model by Lars Nippert (nipponjo/tts_arabic)','license':'Model and frontend include noncommercial components; see upstream notices',
  'variants':[
   {'id':'standard','name':'Standard','model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-ar-nipponjo-mantoq/resolve/fadaf746a1eb089f303257cc50f5f08522bf1938/model.onnx','config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/fastpitch-ar-nipponjo-mantoq/resolve/fadaf746a1eb089f303257cc50f5f08522bf1938/config.json','vocoder_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/hifigan-ar-nipponjo/resolve/c93a80616dee828de265d456989a365050728868/model.onnx','vocoder_config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/hifigan-ar-nipponjo/resolve/c93a80616dee828de265d456989a365050728868/vocoder.json','vocoder_folder':'tts-arabic-hifigan','phoneme_type':'mantoq'},
  ]},
 {'id':'optispeech-lightspeech-en-us-emily','name':'OptiSpeech LightSpeech Emily','language':'English (United States)','engine':'OptiSpeech','quality':'LightSpeech FP32','speakers':1,'optispeech_native':True,
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-lightspeech_emily-espeak/resolve/6ece5e7116c1a99d06e8db22c40960de8fcfe76e/model.onnx',
  'config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-lightspeech_emily-espeak/resolve/6ece5e7116c1a99d06e8db22c40960de8fcfe76e/config.json',
  'url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-lightspeech_emily-espeak','lang':'en-us','source':'OpenVoiceOS Model Exports; original model by mush42','license':'OptiSpeech software: MIT; mirrored model card does not declare a weight license'},
 {'id':'optispeech-lightspeech-en-us-mike','name':'OptiSpeech LightSpeech Mike','language':'English (United States)','engine':'OptiSpeech','quality':'LightSpeech FP32','speakers':1,'optispeech_native':True,
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-lightspeech_mike-espeak/resolve/966146767f7f16bd7d0649281c0d954fa3000645/model.onnx',
  'config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-lightspeech_mike-espeak/resolve/966146767f7f16bd7d0649281c0d954fa3000645/config.json',
  'url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-lightspeech_mike-espeak','lang':'en-us','source':'OpenVoiceOS Model Exports; original model by mush42','license':'OptiSpeech software: MIT; mirrored model card does not declare a weight license'},
 {'id':'optispeech-convnext-en-us-emily','name':'OptiSpeech ConvNeXt Emily','language':'English (United States)','engine':'OptiSpeech','quality':'ConvNeXt FP32','speakers':1,'optispeech_native':True,
  'model_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-convnext_emily-espeak/resolve/ef453a6a81ae477d08393596f8a7650457b8c428/model.onnx',
  'config_url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-convnext_emily-espeak/resolve/ef453a6a81ae477d08393596f8a7650457b8c428/config.json',
  'url':'https://huggingface.co/OpenVoiceOS-Model-Exports/optispeech-en_us-convnext_emily-espeak','lang':'en-us','source':'OpenVoiceOS Model Exports; original model by mush42','license':'OptiSpeech software: MIT; mirrored model card does not declare a weight license'},
 {'id':'piper-community-ar_AE-emirati-female','name':'Emirati Female','language':'Arabic (United Arab Emirates)','engine':'VITS / Piper','quality':'Community','speakers':1,'raw_piper':True,
  'model_url':'https://huggingface.co/vadimbelsky/arabic-emirati-female-piper/resolve/main/arabic-emirati-female-model.onnx',
  'config_url':'https://huggingface.co/vadimbelsky/arabic-emirati-female-piper/resolve/main/arabic-emirati-female-model.onnx.json',
  'lang':'ar-AE','license':'MIT','source':'Hugging Face: vadimbelsky/arabic-emirati-female-piper'},
 {'id':'piper-community-fa_IR-mana-medium','name':'Mana Persian','language':'Persian (Iran)','engine':'VITS / Piper','quality':'Medium community','speakers':1,'raw_piper':True,
  'model_url':'https://huggingface.co/MahtaFetrat/Mana-Persian-Piper/resolve/main/fa_IR-mana-medium.onnx',
  'config_url':'https://huggingface.co/MahtaFetrat/Mana-Persian-Piper/resolve/main/fa_IR-mana-medium.onnx.json',
  'lang':'fa-IR','license':'MIT','source':'Hugging Face: MahtaFetrat/Mana-Persian-Piper'},
 {'id':'tinytts-english-onnx','name':'TinyTTS English','language':'English (United States)','engine':'TinyTTS','quality':'ONNX FP32','speakers':1,'url':TINY_TTS_RAW+'/onnx/text_encoder.onnx','tinytts_native':True,'repo_url':TINY_TTS_RAW,'model_files':[
  {'remote':'onnx/text_encoder.onnx','local':'onnx/text_encoder.onnx'},{'remote':'onnx/duration_predictor.onnx','local':'onnx/duration_predictor.onnx'},{'remote':'onnx/flow.onnx','local':'onnx/flow.onnx'},{'remote':'onnx/decoder.onnx','local':'onnx/decoder.onnx'},{'remote':'tiny_tts/text/cmudict.rep','local':'cmudict.rep'},{'remote':'tiny_tts/text/symbols.py','local':'symbols.py'}],
  'lang':'en-us','source':'GitHub: tronghieuit/tiny-tts'},
 *_pocket_models(),
 {'id':'sherpa-onnx-supertonic-3-tts-int8-2026-05-11','name':'Supertonic 3','language':'Multilingual (31 languages)','languages':list(SUPERTONIC_LANGUAGES),'language_variants':SUPERTONIC_LANGUAGES,'engine':'Supertonic','quality':'INT8','speakers':10,'speaker_names':SUPERTONIC_SPEAKERS,'url':f'{PIPER_PREFIX}/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2','duration_predictor':'duration_predictor.int8.onnx','text_encoder':'text_encoder.int8.onnx','vector_estimator':'vector_estimator.int8.onnx','vocoder':'vocoder.int8.onnx','tts_json':'tts.json','unicode_indexer':'unicode_indexer.bin','voice_style':'voice.bin','num_steps':5,'lang':'en','source':'Hugging Face: Supertone/supertonic-3'},
 {'id':'kokoro-en-v0_19','name':'Kokoro English 0.19','language':'English','engine':'Kokoro','quality':'Full precision','speakers':11,'url':f'{PIPER_PREFIX}/kokoro-en-v0_19.tar.bz2','model':'model.onnx','speaker_names':KOKORO_V019,'lang':'en-us'},
 {'id':'matcha-icefall-en_US-ljspeech','name':'Matcha LJSpeech English','language':'English (United States)','engine':'Matcha','quality':'Full precision','speakers':1,'url':f'{PIPER_PREFIX}/matcha-icefall-en_US-ljspeech.tar.bz2','acoustic_model':'model-steps-3.onnx','vocoder':'vocos-22khz-univ.onnx','extra_files':[{'url':'https://github.com/k2-fsa/sherpa-onnx/releases/download/vocoder-models/vocos-22khz-univ.onnx','name':'vocos-22khz-univ.onnx'}],'tokens':'tokens.txt','data_dir':'espeak-ng-data','lang':'en-us','source':'Hugging Face: csukuangfj/matcha-icefall-en_US-ljspeech'},
 {'id':'matcha-icefall-zh-baker','name':'Matcha Baker Chinese','language':'Chinese (Mandarin)','engine':'Matcha','quality':'Full precision','speakers':1,'url':f'{PIPER_PREFIX}/matcha-icefall-zh-baker.tar.bz2','acoustic_model':'model-steps-3.onnx','vocoder':'vocos-22khz-univ.onnx','extra_files':[{'url':'https://github.com/k2-fsa/sherpa-onnx/releases/download/vocoder-models/vocos-22khz-univ.onnx','name':'vocos-22khz-univ.onnx'}],'tokens':'tokens.txt','lexicon':'lexicon.txt','rule_fsts':['phone.fst','date.fst','number.fst'],'lang':'zh','source':'Hugging Face: csukuangfj/matcha-icefall-zh-baker'},
 {'id':'vits-inflect-en-nano-v2','name':'Inflect Nano v2 English','language':'English','engine':'Inflect','quality':'Full precision Nano','speakers':1,'url':f'{PIPER_PREFIX}/vits-inflect-en-nano-v2.tar.bz2','model':'model.onnx','lang':'en-us','source':'Hugging Face: csukuangfj/Inflect-Nano-v2-ONNX'},
 {'id':'vits-inflect-en-micro-v2','name':'Inflect Micro v2 English','language':'English','engine':'Inflect','quality':'Full precision Micro','speakers':1,'url':f'{PIPER_PREFIX}/vits-inflect-en-micro-v2.tar.bz2','model':'model.onnx','lang':'en-us','source':'Hugging Face: csukuangfj/Inflect-Micro-v2-ONNX'},
 {'id':'vits-melo-tts-en','name':'Melo English','language':'English','engine':'Melo','quality':'Full precision','speakers':5,'speaker_names':['EN-Default','EN-US','EN-BR','EN_INDIA','EN-AU'],'url':f'{PIPER_PREFIX}/vits-melo-tts-en.tar.bz2','model':'model.onnx','lang':'en-us','source':'Hugging Face: myshell-ai/MeloTTS-English'},
 {'id':'vits-melo-tts-zh_en','name':'Melo Chinese-English','language':'Chinese / English','engine':'Melo','quality':'Full precision','speakers':1,'url':f'{PIPER_PREFIX}/vits-melo-tts-zh_en.tar.bz2','model':'model.onnx','lang':'zh-cn','languages':['zh-cn','en-us'],'source':'Hugging Face: myshell-ai/MeloTTS-Chinese'},
]
NATIVE_MODELS += _phoonnx_frontend_models()
NATIVE_MODELS += _phonon_public_models()
_VANIQ_REVISION = 'b44ba2107983b7bc0704ffe52f4a3c3ef2a7ca86'
_VANIQ_SOURCE = 'https://huggingface.co/Abiray/Vaniq-Edge'
_VANIQ_FILES = (
    ('model.onnx','onnx/vaniq_edge_dynamic.onnx','8e476851c3fe4c211d951ece886085433742b301074a8c37ce2a9e06127f99df'),
    ('config.json','config.json','2f6a49aa906b1336c8171cccebd77c0a66e89f6a675a458fe00c3dea67db9685'),
    ('LICENSE','LICENSE','f6b8979ebb8e06d3d63a472fe93a5e3e4304d109de92c6e3a504d729c33e3bd6'),
    ('THIRD_PARTY_NOTICES.md','THIRD_PARTY_NOTICES.md','52faf1daeb825954ff3c9de952db4a91acbb06a1bf663f9ca0b024337985e749'),
)
NATIVE_MODELS.append({
    'id':'vaniq-edge-en-us','name':'Vaniq-Edge English','language':'English',
    'engine':'Vaniq','quality':'FP32 24 kHz','speakers':1,'lang':'en-us',
    'vaniq_native':True,'url':_VANIQ_SOURCE,'source':'Abiray; VITS architecture by Jaehyeon Kim et al.',
    'license':'MIT model; GPL-compatible eSpeak and Unidecode frontend components',
    'model_revision':_VANIQ_REVISION,'required_components':{'vaniq_vits':1},
    'required_files':{'model.onnx':35069427,'config.json':1458,'LICENSE':1062,'THIRD_PARTY_NOTICES.md':748},
    'files':[{'path':name,'url':f'{_VANIQ_SOURCE}/resolve/{_VANIQ_REVISION}/{remote}','sha256':digest}
             for name,remote,digest in _VANIQ_FILES],
})
NATIVE_MODELS += _kokoro_language_packs('kokoro-multi-lang-v1_0','Kokoro 1.0 Full','Full precision',f'{PIPER_PREFIX}/kokoro-multi-lang-v1_0.tar.bz2','model.onnx',KOKORO_V10)
for item in NATIVE_MODELS:
    if item['id'] == 'kokoro-multi-lang-v1_0-ja':
        item['required_components'] = {'kokoro_japanese_readings': 1}
NATIVE_MODELS += _kokoro_language_packs('kokoro-multi-lang-v1_1','Kokoro 1.1 Full','Full precision',f'{PIPER_PREFIX}/kokoro-multi-lang-v1_1.tar.bz2','model.onnx',KOKORO_V11)
NATIVE_MODELS += _glowtts_models()

FALLBACK_KITTEN_MODELS = [
 {'id':'kitten-nano-en-v0_1-fp16','name':'Kitten Nano 0.1 FP16','language':'English','engine':'Kitten','quality':'Nano FP16','speakers':8,'url':f'{PIPER_PREFIX}/kitten-nano-en-v0_1-fp16.tar.bz2','model':'model.fp16.onnx','speaker_names':KITTEN_SPEAKERS,'lang':'en-us','source':'Sherpa-ONNX TTS models'},
 {'id':'kitten-nano-en-v0_2-fp16','name':'Kitten Nano 0.2 FP16','language':'English','engine':'Kitten','quality':'Nano FP16','speakers':8,'url':f'{PIPER_PREFIX}/kitten-nano-en-v0_2-fp16.tar.bz2','model':'model.fp16.onnx','speaker_names':KITTEN_SPEAKERS,'lang':'en-us','source':'Sherpa-ONNX TTS models'},
 {'id':'kitten-mini-en-v0_1-fp16','name':'Kitten Mini 0.1 FP16','language':'English','engine':'Kitten','quality':'Mini FP16','speakers':8,'url':f'{PIPER_PREFIX}/kitten-mini-en-v0_1-fp16.tar.bz2','model':'model.fp16.onnx','speaker_names':KITTEN_SPEAKERS,'lang':'en-us','source':'Sherpa-ONNX TTS models'},
]

def _kitten_item(asset):
    name = str(asset.get('name') or '')
    match = KITTEN_ASSET_RE.fullmatch(name)
    if not match:
        return None
    size_name, language_code, major, minor, precision = match.groups()
    version = f'{int(major)}.{int(minor)}'
    precision = (precision or 'fp32').upper()
    size_label = size_name.title()
    language = {'en':'English'}.get(language_code.lower(), language_code.lower())
    speakers = KITTEN_V08_SPEAKERS if (int(major), int(minor)) >= (0, 8) else KITTEN_SPEAKERS
    return {
        'id': name[:-8],
        'name': f'Kitten {size_label} {version} {precision}',
        'language': language,
        'engine': 'Kitten',
        'quality': f'{size_label} {precision}',
        'speakers': len(speakers),
        'speaker_names': list(speakers),
        'url': str(asset.get('browser_download_url') or f'{PIPER_PREFIX}/{name}'),
        'lang': 'en-us' if language_code.lower() == 'en' else language_code.lower(),
        'source': 'Sherpa-ONNX live TTS catalog',
        'download_size': int(asset.get('size') or 0),
    }

def _read_kitten_cache(cache_path):
    try:
        data = json.loads(cache_path.read_text(encoding='utf-8'))
        items = [_kitten_item(asset) for asset in data if isinstance(asset, dict)]
        return [item for item in items if item]
    except Exception:
        return []

def _load_kitten_catalog(piper_cache_path, refresh=False):
    cache_path = piper_cache_path.with_name('sherpaTtsKittenAssets.json')
    piper_assets_path = piper_cache_path.with_name('sherpaTtsPiperAssets.json')
    if refresh or not cache_path.exists() or not piper_assets_path.exists():
        try:
            request = urllib.request.Request(
                SHERPA_TTS_RELEASE_API,
                headers={
                    'Accept':'application/vnd.github+json',
                    'User-Agent':'NVDA Sonata Sherpa Voices',
                },
            )
            with network.urlopen(request, timeout=30) as response:
                release = json.loads(response.read().decode('utf-8'))
            piper_assets = sorted(asset['name'] for asset in release.get('assets', [])
                                  if isinstance(asset, dict) and str(asset.get('name', '')).startswith('vits-piper-')
                                  and str(asset.get('name', '')).endswith('.tar.bz2'))
            if piper_assets:
                piper_assets_path.parent.mkdir(parents=True, exist_ok=True)
                piper_assets_path.write_text(json.dumps(piper_assets), encoding='utf-8')
            assets = [
                {
                    'name': asset.get('name'),
                    'size': asset.get('size'),
                    'browser_download_url': asset.get('browser_download_url'),
                }
                for asset in release.get('assets', [])
                if isinstance(asset, dict) and KITTEN_ASSET_RE.fullmatch(str(asset.get('name') or ''))
            ]
            if not assets:
                raise RuntimeError('The Sherpa TTS release contained no compatible Kitten models')
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(assets), encoding='utf-8')
        except Exception:
            cached = _read_kitten_cache(cache_path) if cache_path.exists() else []
            if cached:
                return cached
    cached = _read_kitten_cache(cache_path) if cache_path.exists() else []
    return cached or list(FALLBACK_KITTEN_MODELS)


def _piper_archive_names(cache_path):
    """Reconcile the primary feed with real Sherpa assets, not guessed URLs."""
    fallback = Path(__file__).resolve().parents[2]/'resources/piper-sherpa-archives.json'
    for path in (cache_path.with_name('sherpaTtsPiperAssets.json'), fallback):
        try:
            names = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(names, list) and names and all(isinstance(n, str) and n.startswith('vits-piper-') and n.endswith('.tar.bz2') for n in names):
                return set(names)
        except (ValueError, OSError):
            pass
    return set()

def _language_name(meta):
    lang = meta.get('language', {})
    name = lang.get('name_english') or lang.get('name_native') or lang.get('code') or 'Unknown'
    country = lang.get('country_english') or lang.get('country')
    return f"{name} ({country})" if country else name

def _preserved_piper_archive(key):
    """Exact older archive contracts, never inferred from a reused feed name."""
    matches=[source['preserved_archive_offers'][key]
             for source in PIPER_RAW_SOURCES.values()
             if key in source.get('preserved_archive_offers',{})]
    if not matches:
        return None
    if len(matches)!=1:
        raise ValueError('Ambiguous preserved Piper archive: '+key)
    value=matches[0];metadata=value['catalog_metadata']
    count=int(metadata['num_speakers']);ids=list(metadata.get('speaker_id_map',{}).values())
    if metadata['key']!=key or count<1 or (ids and sorted(ids)!=list(range(count))) or (not ids and count!=1):
        raise ValueError('Invalid preserved Piper speaker contract: '+key)
    return value


def _piper_item(key, meta):
    source = PIPER_RAW_SOURCES.get(key)
    if source and source.get('catalog_metadata'):
        # The displayed speakers/language must describe the pinned graph,not a
        # newer or stale same-key feed. Installed profiles still own their data.
        meta = source['catalog_metadata']
    preserved=_preserved_piper_archive(key) if key not in PIPER_RAW_SOURCES else None
    if preserved is not None:
        meta=preserved['catalog_metadata']
    # sherpa release archive names use the Piper catalog key after vits-piper-.
    model_id = 'vits-piper-' + key
    num_speakers = int(meta.get('num_speakers') or 1)
    language = meta.get('language') or {}
    speaker_map = meta.get('speaker_id_map') or {}
    speaker_items = sorted(speaker_map.items(), key=lambda pair: int(pair[1]))
    speaker_names = [name for name, speaker_id in speaker_items]
    speaker_ids = [int(speaker_id) for name, speaker_id in speaker_items]
    if not speaker_names:
        speaker_names = ['Default speaker']
        speaker_ids = [0]
    language_family = str(language.get('family') or '').lower()
    language_code = str(language.get('code') or '')
    quality = meta.get('quality') or 'standard'
    voice_name = meta.get('name') or key
    preview_base = None
    if language_family and language_code:
        preview_base = f'{PIPER_SAMPLES_PREFIX}/' + quote(f'{language_family}/{language_code}/{voice_name}/{str(quality).lower()}', safe='/')
    item = {
        'id': model_id,
        'name': voice_name,
        'language': _language_name(meta),
        'engine': 'VITS / Piper',
        'quality': quality,
        'speakers': num_speakers,
        'speaker_names': speaker_names,
        'speaker_ids': speaker_ids,
        'preview_base': preview_base,
        'url': f'{PIPER_PREFIX}/{model_id}.tar.bz2',
        'model': 'model.onnx',
        'piper_key': key,
        'lang': language_code or language_family or 'und',
    }
    if model_id == SERBSKI_ID:
        item['name'] = voice_display_name(model_id,voice_name)
        item['language'] = voice_display_language(model_id,item['language'])
        item['speaker_languages'] = ['dsb','hsb']
        item['limitations'] = SERBSKI_DETAILS
    if key == 'pt_PT-tugão-medium':
        # The original display/catalog name is Unicode; Sherpa's asset alias
        # is ASCII. Encoding alone cannot repair a differently named archive.
        item['url'] = f'{PIPER_PREFIX}/vits-piper-pt_PT-tugao-medium.tar.bz2'
        item['data_dir'] = 'espeak-ng-data'
        item['model_revision'] = 'sherpa-tugao-shared-espeak-v1'
    if key in PIPER_PREVIEW_AVAILABILITY:
        item['preview_speaker_ids'] = PIPER_PREVIEW_AVAILABILITY[key]
        if not item['preview_speaker_ids']:
            item['preview_base'] = None
    if preserved is not None:
        for field in ('name','preview_base','source','license','limitations'):
            if field in preserved:
                item[field]=preserved[field]
    if key in PIPER_RAW_SOURCES:
        source = PIPER_RAW_SOURCES[key]
        item.update(source)
        item.update(raw_piper=True, url=source['model_card_url'],
                    required_components={'piper_raw': 1},
                    source='Original Piper ONNX; rhasspy/piper-voices; see the pinned model card',
                    license=source['license'])
    if key == 'he_IL-saspeech-medium':
        # This upstream voice uses Nakdimon + Hebrew IPA, not eSpeak, and has
        # no corresponding Sherpa release archive. Preserve its catalog ID.
        repo = 'https://huggingface.co/rhasspy/piper-voices'
        revision = '5041a7a49ae5b3a0f30e6837769eb03fdbb231bd'
        base = f'{repo}/resolve/{revision}/he/he_IL/saspeech/medium'
        frontend = 'https://raw.githubusercontent.com/OHF-Voice/piper1-gpl/619f513580c04dff5ef9a680f6f3f6979ed94d2e/src/piper/hebrew/nakdimon.onnx'
        item.update({
            'raw_piper': True, 'hebrew_frontend': True,
            'model_url': f'{base}/he_IL-saspeech-medium.onnx',
            'config_url': f'{base}/he_IL-saspeech-medium.onnx.json',
            'model_sha256': '3dc067debc9e782a8a0d095dbb58786648743d406366dcc2aa81009660873b4d',
            'model_config_sha256': 'e9800a282a6cf2e44b3ad97f640b38e35ed246dfe070458d13bfcf206befc5bf',
            'frontend_files': [
                {'name': 'nakdimon.onnx', 'url': frontend, 'sha256': '9ff491dcc7d66392019d427a98b97d5de10c0d721628ae740858174ae22b190e'},
                {'name': 'MODEL_CARD', 'url': f'{base}/MODEL_CARD', 'sha256': '78846f04e22c2912a1af332026cff9063b711dd7c9bb7c0c8c505e6c2e984ba6'},
            ],
            'url': repo, 'lang': 'he_IL',
            'license': 'SASPEECH custom non-commercial terms; no commercial, broadcast or political use. See https://www.openslr.org/134 and the upstream model card. Nakdimon frontend has separate notices; not all model weights are permissively licensed.',
            'source': 'rhasspy/piper-voices (saspeech); OHF-Voice/Piper Hebrew frontend; Nakdimon by Elazar Gershuni and Yuval Pinter',
        })
    return item

def piper_preview_url(item, speaker_id):
    """Do not offer a sample known absent; never filter acoustic speakers."""
    if not item or not item.get('preview_base'):
        return None
    available = item.get('preview_speaker_ids')
    if available is not None and int(speaker_id) not in available:
        return None
    return f"{item['preview_base']}/speaker_{int(speaker_id)}.mp3"


def _openvoiceos_license(record):
    tags = record.get('tags') or []
    for tag in tags:
        if isinstance(tag, str) and tag.startswith('license:'):
            slug = tag.partition(':')[2].casefold()
            if slug in OPENVOICEOS_PIPER_LICENSES:
                return slug
    card_data = record.get('cardData') or {}
    slug = str(card_data.get('license') or '').casefold()
    return slug if slug in OPENVOICEOS_PIPER_LICENSES else None

def _openvoiceos_piper_item(record):
    """Convert one explicit-license OpenVoiceOS repository to a raw Piper item."""
    if not isinstance(record, dict):
        return None
    repo_id = str(record.get('id') or record.get('modelId') or '')
    match = OPENVOICEOS_PIPER_RE.fullmatch(repo_id)
    if not match or record.get('private') or record.get('disabled') or record.get('gated'):
        return None
    license_slug = _openvoiceos_license(record)
    if not license_slug:
        return None
    filenames = {
        str(sibling.get('rfilename') or '')
        for sibling in (record.get('siblings') or [])
        if isinstance(sibling, dict)
    }
    model_files = sorted(
        filename for filename in filenames
        if filename.endswith('.onnx') and f'{filename}.json' in filenames
    )
    # Do not guess between multiple exports. A future repository with more than
    # one model must describe which export belongs in the NVDA catalog.
    if len(model_files) != 1:
        return None
    language_code, voice_slug = match.groups()
    model_file = model_files[0]
    encoded_repo = quote(repo_id, safe='/')
    encoded_model = quote(model_file, safe='/')
    voice_name = ' '.join(part.capitalize() for part in re.split(r'[-_]+', voice_slug))
    return {
        'id': 'openvoiceos-piper-' + re.sub(r'[^a-z0-9]+', '-', repo_id.casefold()).strip('-'),
        'name': voice_name,
        'language': OPENVOICEOS_LANGUAGE_NAMES.get(language_code, language_code),
        'engine': 'VITS / Piper',
        'quality': 'OpenVoiceOS FP32',
        'speakers': 1,
        'speaker_names': ['Default speaker'],
        'speaker_ids': [0],
        'raw_piper': True,
        'model_url': f'https://huggingface.co/{encoded_repo}/resolve/main/{encoded_model}',
        'config_url': f'https://huggingface.co/{encoded_repo}/resolve/main/{encoded_model}.json',
        'url': f'https://huggingface.co/{encoded_repo}',
        'lang': language_code,
        'license': OPENVOICEOS_PIPER_LICENSES[license_slug],
        'source': f'Hugging Face: {repo_id}',
    }

def _read_openvoiceos_piper_cache(cache_path):
    try:
        records = json.loads(cache_path.read_text(encoding='utf-8'))
    except Exception:
        return []
    if not isinstance(records, list):
        return []
    items = [_openvoiceos_piper_item(record) for record in records]
    return [item for item in items if item]

def _load_openvoiceos_piper_catalog(piper_cache_path, refresh=False):
    """Load an independent Piper feed without risking the primary catalog."""
    cache_path = piper_cache_path.with_name('openVoiceOsPiperVoices.json')
    if refresh or not cache_path.exists():
        try:
            request = urllib.request.Request(
                OPENVOICEOS_PIPER_API,
                headers={'User-Agent':'NVDA Sonata Sherpa Voices'},
            )
            with network.urlopen(request, timeout=30) as response:
                records = json.loads(response.read().decode('utf-8'))
            relevant = [
                record for record in records
                if isinstance(record, dict)
                and OPENVOICEOS_PIPER_RE.fullmatch(str(record.get('id') or record.get('modelId') or ''))
            ] if isinstance(records, list) else []
            if not relevant:
                raise RuntimeError('The OpenVoiceOS catalog contained no Piper repositories')
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(relevant), encoding='utf-8')
        except Exception:
            # This is an optional second source. Network or format failures must
            # neither hide the main Piper catalog nor erase the last good cache.
            pass
    return _read_openvoiceos_piper_cache(cache_path) if cache_path.exists() else []

def downloadable_offers(items):
    return [item for item in items if item['id'] not in WITHHELD_DOWNLOAD_IDS]


def load_catalog(cache_path: Path, refresh=False):
    piper = None
    if refresh or not cache_path.exists():
        try:
            req = urllib.request.Request(PIPER_CATALOG_URL, headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
            with network.urlopen(req, timeout=30) as response:
                piper = json.loads(response.read().decode('utf-8'))
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(piper), encoding='utf-8')
        except Exception:
            if cache_path.exists():
                piper = json.loads(cache_path.read_text(encoding='utf-8'))
            elif refresh:
                raise
    elif cache_path.exists():
        piper = json.loads(cache_path.read_text(encoding='utf-8'))
    result = list(NATIVE_MODELS)
    # This opt-in developer feed lives in user data, never in the add-on.
    # Public model URLs are added only after a host publishes the exact assets.
    local_silero = cache_path.with_name("silero-local-catalog.json")
    if local_silero.is_file():
        from .silero_catalog import read_local_catalog
        try:
            result.extend(read_local_catalog(local_silero))
        except (ValueError, OSError, KeyError, TypeError):
            # A broken optional developer feed must not hide normal models.
            import logging
            logging.getLogger(__name__).warning("Ignoring invalid local Silero catalog", exc_info=True)
    result.extend(_load_kitten_catalog(cache_path, refresh=refresh))
    result.extend(_load_openvoiceos_piper_catalog(cache_path, refresh=refresh))
    if isinstance(piper, dict):
        # New qualified voices remain discoverable with an older cached feed.
        piper=dict(piper)
        for key,source in PIPER_RAW_SOURCES.items():
            if source.get('catalog_metadata'):
                piper.setdefault(key,source['catalog_metadata'])
            for archive_key,archive in source.get('preserved_archive_offers',{}).items():
                piper.setdefault(archive_key,archive['catalog_metadata'])
        available = _piper_archive_names(cache_path)
        for key, value in sorted(piper.items()):
            if key in PIPER_RETIRED_OFFERS:
                continue
            item = _piper_item(key, value)
            if item.get('raw_piper') or item['url'].rsplit('/', 1)[-1] in available:
                result.append(item)
            else:
                import logging
                logging.getLogger(__name__).warning('Withholding Piper offer without a verified compatible download: %s', key)
    return downloadable_offers(result)


# Also expose these offers to startup reconciliation, not just the manager list.
_hosted_spec = importlib.util.spec_from_file_location('sonata_hosted_catalog', Path(__file__).with_name('hosted_archive.py'))
_hosted_module = importlib.util.module_from_spec(_hosted_spec)
_hosted_spec.loader.exec_module(_hosted_module)
_hosted_items = _hosted_module.read_catalog()
_hosted_ids = {item['id'] for item in _hosted_items}
NATIVE_MODELS = [item for item in NATIVE_MODELS if item['id'] not in _hosted_ids] + _hosted_items

_kitten2_path=Path(__file__).resolve().parents[2]/'libs/sonata_kitten2.py'
_kitten2_module=_https_sys.modules.get('sonata_kitten2')
if _kitten2_module is None:
    _kitten2_spec=importlib.util.spec_from_file_location('sonata_kitten2',_kitten2_path)
    _kitten2_module=importlib.util.module_from_spec(_kitten2_spec)
    _https_sys.modules['sonata_kitten2']=_kitten2_module
    _kitten2_spec.loader.exec_module(_kitten2_module)
elif Path(_kitten2_module.__file__).resolve()!=_kitten2_path.resolve():
    raise ImportError('A different Kitten2 contract is loaded; restart required')
NATIVE_MODELS.extend(_kitten2_module.offers())
_tiny_voca_items=json.loads((Path(__file__).resolve().parents[2]/'resources/tiny-voca-models.json').read_text(encoding='utf8'))
for _item in _tiny_voca_items:
    _item['required_files']={asset['path']:asset['size'] for asset in _item['files']}
NATIVE_MODELS.extend(_tiny_voca_items)
_kitsune_path=Path(__file__).resolve().parents[2]/'libs/sonata_kitsune.py'
_kitsune_spec=importlib.util.spec_from_file_location('sonata_kitsune',_kitsune_path)
_kitsune_module=importlib.util.module_from_spec(_kitsune_spec)
_kitsune_spec.loader.exec_module(_kitsune_module)
NATIVE_MODELS.append(_kitsune_module.offer())
_lightweight_path=Path(__file__).resolve().parents[2]/'libs/sonata_lightweight_tts.py'
_lightweight_spec=importlib.util.spec_from_file_location('sonata_lightweight_tts',_lightweight_path)
_lightweight_module=importlib.util.module_from_spec(_lightweight_spec)
_lightweight_spec.loader.exec_module(_lightweight_module)
NATIVE_MODELS.extend(_lightweight_module.offers())
_compact_path=Path(__file__).resolve().parents[2]/'libs/sonata_compact_tts.py'
_compact_spec=importlib.util.spec_from_file_location('sonata_compact_tts',_compact_path)
_compact_module=importlib.util.module_from_spec(_compact_spec)
_compact_spec.loader.exec_module(_compact_module)
_compact_items=_compact_module.offers()
_compact_ids={item['id'] for item in _compact_items}
NATIVE_MODELS=[item for item in NATIVE_MODELS if item['id'] not in _compact_ids]+_compact_items
_language_backend_path=Path(__file__).resolve().parents[2]/'libs/sonata_language_backends1211.py'
_language_backend_spec=importlib.util.spec_from_file_location('sonata_language_backends_catalog',_language_backend_path)
_language_backend_module=importlib.util.module_from_spec(_language_backend_spec)
_language_backend_spec.loader.exec_module(_language_backend_module)
NATIVE_MODELS.extend(_language_backend_module.offers())
for _offer in NATIVE_MODELS:
    _offer['name'] = voice_display_name(_offer['id'], _offer['name'])
NATIVE_MODELS.append(_kale_model())
NATIVE_MODELS.append(_pawp_model())
NATIVE_MODELS.append(_kale_tiny_model())
NATIVE_MODELS.append(_ovoz_model())
NATIVE_MODELS.append(_tiny_swara_model())
# Same English installation identity:explicit Manager update owns migration.
# Historical April route helpers remain for existing installed profiles only.
def _english_update_offer():
    # Preserve catalog's existing pure-file import entry point;do not load the
    # parent NVDA UI package merely to inspect a download offer.
    import types,importlib
    folder=Path(__file__).resolve().parent
    package='_sonata_english_contract_'+str(abs(hash(str(folder))))
    if package not in _https_sys.modules:
        namespace=types.ModuleType(package);namespace.__path__=[str(folder)]
        _https_sys.modules[package]=namespace
    return importlib.import_module(package+'.pocket_english_upgrade').release_entry()
_english_offer = _english_update_offer()
NATIVE_MODELS = [m for m in NATIVE_MODELS if m['id'] != _english_offer['id']] + [_english_offer]
# Exact public Coqui exports admitted only after isolated Manager/helper proof.
NATIVE_MODELS.extend(json.loads((Path(__file__).resolve().parents[2] / 'resources/coqui-public-models.json').read_text(encoding='utf8')))

_mesm_path=Path(__file__).resolve().parents[2]/'libs/sonata_mesm_tts.py'
_mesm_spec=importlib.util.spec_from_file_location('sonata_mesm_catalog',_mesm_path)
_mesm_contract=importlib.util.module_from_spec(_mesm_spec);_mesm_spec.loader.exec_module(_mesm_contract)
NATIVE_MODELS.extend(_mesm_contract.offers())

_linnet_path=Path(__file__).resolve().parents[2]/'libs/sonata_linnet.py'
_linnet_spec=importlib.util.spec_from_file_location('sonata_linnet_catalog',_linnet_path)
_linnet_contract=importlib.util.module_from_spec(_linnet_spec);_linnet_spec.loader.exec_module(_linnet_contract)
NATIVE_MODELS.extend(_linnet_contract.offers())
