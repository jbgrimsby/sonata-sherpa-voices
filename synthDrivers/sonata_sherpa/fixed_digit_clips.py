"""Verified optional model audio, not a number-word converter or voice setting.

Only original unsigned decimal digits for explicitly qualified Africa selectors
are eligible. Never infer a digit from a spoken word or accept paths from IPC.
Multi-digit values are deliberately read digit by digit, preserving zeroes.
"""
from array import array
from functools import lru_cache
import hashlib
import io
import json
from pathlib import Path
import sys
import unicodedata
import wave

ROOT = Path(__file__).resolve().parents[2] / 'resources' / 'pocket_fixed_digits' / 'wolof'
LANGUAGES = frozenset(('fat','gaa','twi','ewe','hau','ibo','kin','run','lin',
                       'kri','yor','zul','wol','nya','nso','xho','mlg','ven','tso','lug','nzi','ssw',
                       'ndo','mfe','sag','her','kab','bem','sna','kik','tir','dga','nba','umb','mos','kea','urh','pov'))
MAX_DIGITS = 256
PARTIAL_VALUES={'dyu':frozenset(range(1,10)),'kmb':frozenset(range(1,10)),
                'lub':frozenset(range(1,10)),'sop':frozenset(range(1,10)),
                'bin':frozenset((0,1,2,3,4,5,7,8,9)),
                'seh':frozenset(range(1,10)), 'ngl':frozenset((1,2,3,4,5,6,9)),
                'vmw':frozenset((1,2,4,5,6,7,9)), 'mgh':frozenset(range(1,10)),
                'yao':frozenset((4,5,9)), 'bci':frozenset(range(8)),
                'din':frozenset((1,2,3,4,5,6,7,9)), 'nse':frozenset(range(1,10)),
                'lue':frozenset(range(1,10)), 'rng':frozenset(range(1,10)),
                'tsc':frozenset((6,7,8))}
PARTIAL_LANGUAGES=frozenset(PARTIAL_VALUES)
# These original sources publish phonetic counts, not established orthographic
# words. Use their qualified audio only; never insert IPA into ordinary G2P.
AUDIO_ONLY_VALUES={
    'aha':frozenset((1,3,4,5,6,8,9)), 'dua':frozenset(range(1,10)),
    'iso':frozenset(range(1,10)), 'ajg':frozenset(range(1,9)),
    'bsq':frozenset((1,2,3,4,6,7,8,9)), 'daf':frozenset((1,3,5,6,7,8)),
    'ewo':frozenset((1,2,3,4,5,6,7,9)), 'fon':frozenset((1,2,4,6,7,9)),
    'guw':frozenset((1,2,4,6,7,8)), 'kss':frozenset((1,2,3,4,5,7,8,9)),
    'mer':frozenset(range(1,10)), 'tiv':frozenset((1,4,8)),
    'tll':frozenset(range(1,10)), 'xpe':frozenset((1,2,3,4,5,6,8,9)),
    'ada':frozenset(range(1,10)), 'bas':frozenset((1,2,3,4,5,6,9)),
    'bum':frozenset((1,3,4,5,6,7,9)), 'kam':frozenset(range(1,10)),
    'leh':frozenset(range(1,10)), 'lom':frozenset((1,2,3,4,6,7,8,9)),
    'lun':frozenset((1,2,4,5,6,7,8,9)), 'ngb':frozenset(range(1,9)),
    'nnb':frozenset(range(1,10)), 'sfw':frozenset(range(1,10)),
    'toi':frozenset((6,7,8,9)), 'cjk':frozenset((6,8,9)),
    'cce':frozenset((4,)), 'tui':frozenset(range(1,10)),
    'toh':frozenset((1,2,4,5,6)), 'shr':frozenset((2,4,8)),
    'gur':frozenset(range(1,10)), 'tum':frozenset(range(1,10)),
    'tog':frozenset((4,)), 'naq':frozenset((4,5,7)),
    'kbp':frozenset((1,2,3,4,5,9)),
}
AUDIO_ONLY_LANGUAGES=frozenset(AUDIO_ONLY_VALUES)


def qualified_values(language):
    if not isinstance(language,str):return frozenset()
    if language in LANGUAGES:return frozenset(range(10))
    return PARTIAL_VALUES.get(language,AUDIO_ONLY_VALUES.get(language,frozenset()))


def _source_digits(source):
    if not isinstance(source,str) or not 1 <= len(source) <= MAX_DIGITS + 1:
        return None
    # A single sentence/list terminator is not a decimal or grouping field.
    # Keep it bound to the original request rather than synthesizing a bare
    # number word or a second punctuation-only model request.
    body=source[:-1] if source[-1] in '.!?,;:…' else source
    if not 1 <= len(body) <= MAX_DIGITS or not body.isdecimal():return None
    return [unicodedata.decimal(c) for c in body]


def language_for(metadata):
    if (metadata.get('engine') != 'pocket_native' or metadata.get('pocket_family') != 'africa'):
        return None
    bundle = metadata.get('pocket_bundle')
    if not isinstance(bundle, str) or not bundle.startswith('africa-tts-'):
        return None
    code = bundle[len('africa-tts-'):]
    return code if qualified_values(code) else None


def request_token(text, metadata):
    language = language_for(metadata)
    if language is None or not isinstance(text, str):
        return None
    source = text.strip()
    digits = _source_digits(source)
    if digits is None or any(v not in qualified_values(language) for v in digits):
        return None
    if language == 'wol' and len(source) == 1:
        # Preserve the installed internal57 request contract and diagnostics.
        return dict(schema=1, language='wol', digit=unicodedata.decimal(source), source=source)
    return dict(schema=2, language=language,
                digits=digits, source=source)


def validate_token(token, text, language, african_model):
    if isinstance(token, dict) and type(token.get('schema')) is int and token['schema'] == 2:
        if (not african_model or not qualified_values(language) or
                set(token) != {'schema','language','digits','source'} or token['language'] != language or
                not isinstance(text, str) or not isinstance(token['source'], str) or
                _source_digits(token['source']) is None or
                text.strip() != token['source'] or type(token['digits']) is not list or
                any(type(v) is not int for v in token['digits']) or
                token['digits'] != _source_digits(token['source']) or
                any(v not in qualified_values(language) for v in token['digits'])):
            raise ValueError('Invalid native fixed-number request')
        return tuple(token['digits'])
    if (not african_model or language != 'wol' or not isinstance(token, dict) or
            set(token) != {'schema', 'language', 'digit', 'source'} or
            type(token['schema']) is not int or token['schema'] != 1 or
            token['language'] != 'wol' or type(token['digit']) is not int or
            not 0 <= token['digit'] <= 9 or not isinstance(text, str)):
        raise ValueError('Invalid Wolof fixed-digit request')
    source = token['source']
    if (not isinstance(source, str) or len(source) != 1 or not source.isdecimal() or
            text.strip() != source or unicodedata.decimal(source) != token['digit']):
        raise ValueError('Wolof fixed-digit request does not match its original digit')
    return token['digit']


@lru_cache(maxsize=1)
def _manifest():
    with (ROOT / 'manifest.json').open('rb') as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError('Wolof digit manifest exceeds its bound')
    data = json.loads(raw)
    if (data.get('schema') != 1 or data.get('selector') != 'africa-tts-wol' or
            set(data.get('digits', {})) != {str(v) for v in range(10)}):
        raise ValueError('Wolof digit manifest is incomplete')
    return data['digits']


@lru_cache(maxsize=10)
def load_pcm(value):
    if type(value) is not int or not 0 <= value <= 9:
        raise ValueError('Fixed digit outside 0-9')
    entry = _manifest()[str(value)]
    size = entry['bytes']
    if type(size) is not int or not 44 < size < 192000:
        raise ValueError('Wolof digit audio exceeds its bound')
    try:
        with (ROOT / (str(value) + '.wav')).open('rb') as stream:
            raw = stream.read(size + 1)
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise ValueError('Wolof digit audio integrity check failed')
        with wave.open(io.BytesIO(raw), 'rb') as source:
            if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (2, 2, 24000, 'NONE'):
                raise ValueError('Unexpected Wolof digit audio format')
            if not 2400 <= source.getnframes() <= 48000:
                raise ValueError('Unexpected Wolof digit duration')
            samples = array('h', source.readframes(source.getnframes()))
        if sys.byteorder != 'little':
            samples.byteswap()
        mono = samples[::2]
        if mono != samples[1::2] or not any(mono):
            raise ValueError('Wolof digit audio must have equal nonempty channels')
        if sys.byteorder != 'little':
            mono.byteswap()
        return mono.tobytes(), entry['sha256']
    except (OSError, ValueError, wave.Error) as error:
        raise ValueError('Verified Wolof digit audio is unavailable; reinstall the add-on') from error


@lru_cache(maxsize=17)
def _language_manifest(language):
    if not qualified_values(language) or language == 'wol':
        raise ValueError('Unqualified fixed-number language')
    with (ROOT.parent / language / 'manifest.json').open('rb') as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError('Native digit manifest exceeds its bound')
    data = json.loads(raw)
    if (data.get('schema') != 1 or data.get('selector') != 'africa-tts-' + language or
            data.get('sample_rate') != 24000 or
            set(data.get('digits', {})) != {str(v) for v in qualified_values(language)}):
        raise ValueError('Native digit manifest is incomplete')
    return data['digits']


@lru_cache(maxsize=32)
def load_digit_pcm(language, value):
    """Bounded global LRU; never retain every language's PCM in memory."""
    if type(value) is not int or value not in qualified_values(language):
        raise ValueError('Unqualified fixed digit')
    if language == 'wol':
        return load_pcm(value)
    try:
        entry = _language_manifest(language)[str(value)]
        size = entry['bytes']
        if type(size) is not int or not 44 < size < 192000:
            raise ValueError('Native digit audio exceeds its bound')
        with (ROOT.parent / language / (str(value) + '.wav')).open('rb') as stream:
            raw = stream.read(size + 1)
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise ValueError('Native digit audio integrity check failed')
        with wave.open(io.BytesIO(raw), 'rb') as source:
            if (source.getnchannels(),source.getsampwidth(),source.getframerate(),source.getcomptype()) != (2,2,24000,'NONE'):
                raise ValueError('Unexpected native digit format')
            if not 2400 <= source.getnframes() <= 48000:
                raise ValueError('Unexpected native digit duration')
            samples = array('h',source.readframes(source.getnframes()))
        if sys.byteorder != 'little':samples.byteswap()
        mono = samples[::2]
        if mono != samples[1::2] or not any(mono):
            raise ValueError('Native digit channels must be equal and nonempty')
        if sys.byteorder != 'little':mono.byteswap()
        return mono.tobytes(),entry['sha256']
    except (OSError,ValueError,KeyError,TypeError,wave.Error) as error:
        raise ValueError('Verified native digit audio is unavailable; reinstall the add-on') from error
