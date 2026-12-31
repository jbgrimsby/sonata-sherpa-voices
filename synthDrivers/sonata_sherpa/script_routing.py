"""Route incompatible Latin spans, without guessing a document's language.

Only established restricted frontend contracts opt in. No model loads, settings
changes, downloads or text expansion occur while planning these speech spans.
"""
import json
from pathlib import Path
import string
import unicodedata

import regex

from .glowtts_graphemes import TURKISH_COMMON_VOICE, is_turkish_common_voice, turkish_graphemes
from .language_switching import select_voice_for_language

_LATIN = regex.compile(r"\p{Script=Latin}")
_LATIN_WORD = regex.compile(r"(?:(?=\p{Script=Latin})\X)+")
_LETTER = regex.compile(r"\p{Alphabetic}")
_GRAPHEME = regex.compile(r"\X")
_NUMBER_FIELD = regex.compile(r"[+\-\u2212]?\p{Nd}+(?:[.,:/\u066b\u066c\u00a0\u202f\-]\p{Nd}+)*(?:[%‰])?")
_TINY_NUMBER_FIELD = regex.compile(r"(?:[+\-\u2212]\s*)?\p{Nd}+(?:[.,:/\u066b\u066c\u00a0\u202f\-]\p{Nd}+)*(?:\s*[%‰])?")


def supports_latin(voice):
    declared = getattr(voice, "latin_input_supported", None)
    if declared is not None:
        return declared
    metadata = getattr(voice, "metadata", {})
    engine = metadata.get("engine") or getattr(voice, "properties", {}).get("engine")
    catalog_id = str(metadata.get("catalog_id", ""))
    pipeline = metadata.get("pipeline")
    frontend = metadata.get("phoneme_type")
    # Nabra's Arabic diacritizer removes Latin runs, including in its native
    # 7M/82M route. The Sherpa Nabra profile is Arabic-only too.
    if engine == "nabra" or catalog_id.startswith("nabra-"):
        return False
    if frontend == "mantoq" or pipeline == "arabic_split":
        return False
    # A Russian-only G2P does not turn Latin orthography into English phones;
    # pinyin letters are phonetic tokens, not an English-text contract either.
    if frontend in ("vosk", "pinyin"):
        return False
    language = str(getattr(voice, "language", metadata.get("language", ""))).replace("-", "_").split("_")[0]
    languages = getattr(voice, "supported_languages", metadata.get("languages", ()))
    english = any(str(lang).replace("-", "_").split("_")[0] == "en" for lang in languages)
    if pipeline=='kitten2_onnx' and language=='ja':
        return False
    if language == "zh" and not english:
        if engine == "sanotts" or (engine == "vits" and not metadata.get("data_dir")):
            return False
    if pipeline in ("piper_hebrew", "piper_renikud", "ninada_onnx"):
        return False
    if pipeline == "piper_native":
        if frontend == "thai":
            return False
        if frontend == "text" and catalog_id == "vits-piper-uk_UA-ukrainian_tts-medium":
            return False
    return True


def inspect_latin_support(metadata, location):
    """Inspect small input-alphabet declarations once, during discovery.

    None means no additional declaration, not a guarantee of pronunciation.
    Never import model code, load weights or scan a lexicon to answer this.
    Missing/invalid declarations on a literal-symbol frontend are not proof
    that it is a suitable Latin fallback.
    """
    if metadata.get('engine') == 'pocket_native' and isinstance(metadata.get('latin_input_supported'),bool):
        return metadata['latin_input_supported']
    engine = metadata.get("engine")
    frontend = metadata.get("phoneme_type")
    if engine == "silero":
        path = Path(location) / metadata.get("model_dir", ".") / "frontend.json"
    elif engine == "glowtts" or frontend in ("text", "unicode", "grapheme", "graphemes"):
        name = metadata.get("model_config")
        if not name:
            name = "config.json"
        path = Path(location) / name
    else:
        return None
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return False
        if engine == "glowtts" and data.get("phoneme_type", "espeak") not in ("text", "unicode", "grapheme", "graphemes"):
            return None
        if engine == "silero":
            symbols = set(data["symbols"][3:])
            extensions = data.get("ext_alph") or {}
            language = str(metadata.get("language", "")).replace("-", "_").split("_")[0]
            mapping = (extensions.get(language, {}) if data.get("modern")
                       and not set(string.ascii_lowercase) <= set(data["alphabet"]) else {})
            return all(set(mapping.get(ch, ch)) <= symbols for ch in string.ascii_lowercase)
        symbols = set(data["phoneme_id_map"])
        return all(ch in symbols for ch in string.ascii_lowercase)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def latin_voice(voices, base_voice):
    """Keep the user's base voice when capable; otherwise prefer English."""
    if supports_latin(base_voice):
        return base_voice
    capable = [voice for voice in voices if supports_latin(voice)]
    if not capable:
        return None  # The driver creates its ordinary temporary eSpeak voice.
    return select_voice_for_language(capable, capable[0], "en") or capable[0]


def inspect_native_latin(metadata, location):
    """Retain native Latin letters from a qualified literal alphabet.

    Model extension keys use speaker prefixes (aze/uzb), not NVDA language tags
    (az/uz). A native alphabet need not contain all 26 English letters. Inspect
    declarations only; never load weights or invent a transliteration table.
    """
    if (metadata.get('engine') == 'glowtts'
            and metadata.get('catalog_id') == TURKISH_COMMON_VOICE):
        try:
            path = Path(location) / (metadata.get('model_config') or 'config.json')
            if path.stat().st_size > 16 * 1024:
                return frozenset()
            raw = path.read_bytes()
            if is_turkish_common_voice(metadata['catalog_id'], raw):
                return frozenset(ch for ch in json.loads(raw)['phoneme_id_map']
                                 if _LATIN.fullmatch(ch))
        except (OSError, TypeError):
            pass
        return frozenset()
    native_coqui={
        ('phoonnx-coqui-ee-openbible','f7c9c35482ffdf9e12204a6693029f99a605bee0','ee'):
            '4be2edaef16c24c4467f4496040815af5811754f1d460fe7bb14d9a5c64ccbd6',
        ('phoonnx-coqui-ha-openbible','d04183ee7b2389c8bad3add8bf5eea63529ca891','ha'):
            '7f25e29b67cb4652f30d34a60d76db879b9f9b6910d25e843b208896cdaa868b',
        ('phoonnx-coqui-ln-openbible','46d471ee11714d0a36990cb0bba93fa609ec1e35','ln'):
            '5b8f40a4aef225c3d093cd142241adee3636a835a339a77c8a3a858a230f3648',
        ('phoonnx-coqui-yo-openbible','4a9e56ae6d0b2bdd021f27f7d87a549539006a56','yo'):
            '57fbfe71bb0033edbe9e8d390e6d4a9e3a90ffa2b427a47b98344fa0d768d4da',
        ('phoonnx-coqui-tw-akuapem-openbible','23bb0b6d9b275868c92831883ce7ee21c98035c7','tw_GH'):
            '22a97037cf5fe3472f91de8d8564596443915c035338c8dcd216a50acf1c6e7d',
        ('phoonnx-coqui-tw-asante-openbible','59627f7bdcce396cf1fe2be7e268c35283fb5b3e','tw_GH'):
            '2e8d2a6bf6d929b4184ebbdc417cc1c85b9cbbd00bb056489f0f3fe2d1a17376',
    }
    expected=native_coqui.get((metadata.get('catalog_id'),metadata.get('model_revision'),metadata.get('language')))
    if (metadata.get('engine') == 'phoonnx'and expected is not None
            and metadata.get('phoneme_type') == 'graphemes'
            and metadata.get('alphabet') == 'unicode'):
        # These native alphabets do not require all English a..z.
        # Keep only this exact published character capability. This is not a
        # general English fallback,language guess,transliteration or word map.
        import hashlib
        try:
            path=Path(location)/metadata.get('model_config','config.json')
            if path.stat().st_size>16*1024:return frozenset()
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=expected:
                return frozenset()
            data=json.loads(raw.decode('utf8'))
            if data.get('phoneme_type')!='graphemes'or data.get('lang_code','').replace('-','_')!=metadata.get('language','').replace('-','_'):return frozenset()
            return frozenset(ch for ch in data['phoneme_id_map']if len(ch)==1
                and (_LATIN.fullmatch(ch)or unicodedata.category(ch).startswith('M')))
        except (OSError,UnicodeError,ValueError,KeyError,TypeError):
            return frozenset()
    if (metadata.get('engine') == 'phoonnx'
            and metadata.get('catalog_id') in ('phoonnx-ast-miro-unicode', 'phoonnx-ast-dii-unicode')
            and metadata.get('language') == 'ast'
            and metadata.get('phoneme_type') == 'unicode'
            and metadata.get('alphabet') == 'unicode'
            and metadata.get('lowercase_text') is True):
        # This exact 45-token frontend lacks ASCII j, not Asturian support.
        # Do not declare it a general English/Latin fallback. The retained
        # tokenizer canonically decomposes a missing precomposed character
        # only when every constituent is in its vocabulary. Mirror that
        # capability for the finite reviewed vowels and ordinary ñ; never
        # rewrite input, manufacture names, or infer another model's alphabet.
        import hashlib
        try:
            path = Path(location) / metadata.get('model_config', 'config.json')
            if path.stat().st_size > 16 * 1024:return frozenset()
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != 'f2d95eb3c3164d6e6e77ef9f59dc9de79852785059083701f2f7048b0bcf5103':
                return frozenset()
            data = json.loads(raw.decode('utf8'))
            if data.get('phoneme_type') != 'unicode' or data.get('lang_code') != 'ast':return frozenset()
            symbols = set(data['phoneme_id_map'])
            native = {ch for ch in symbols if len(ch) == 1
                      and (_LATIN.fullmatch(ch) or unicodedata.category(ch).startswith('M'))}
            native.update(ch for ch in 'áéíóúüñ'
                          if all(part in symbols for part in unicodedata.normalize('NFD', ch)))
            return frozenset(native)
        except (OSError, UnicodeError, ValueError, KeyError, TypeError):
            return frozenset()
    if metadata.get('engine') != 'silero':
        return frozenset()
    path = Path(location) / metadata.get('model_dir', '.') / 'frontend.json'
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            return frozenset()
        data = json.loads(path.read_text(encoding='utf8'))
        if not data.get('modern'):
            return frozenset()
        symbols = set(data['symbols'][3:])
        extensions = data.get('ext_alph') or {}
        speakers = metadata.get('speakers', {})
        alphabets = []
        for speaker in speakers.values():
            mapping = extensions.get(str(speaker).split('_')[0], {})
            alphabets.append({ch for ch, value in mapping.items()
                              if ch and value and _LATIN.fullmatch(ch)
                              and set(value) <= symbols})
        return frozenset.intersection(*(frozenset(a) for a in alphabets)) if alphabets else frozenset()
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()


def inspect_native_words(metadata, location):
    """Preserve only existing validated lexical aliases for this frontend."""
    if metadata.get('engine') != 'silero':
        return frozenset()
    path = Path(location) / metadata.get('model_dir', '.') / 'frontend.json'
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            return frozenset()
        data = json.loads(path.read_text(encoding='utf8'))
        symbols = set(data['symbols'])
        if 'н' not in symbols or 'n' in symbols:
            return frozenset()
        language = str(metadata.get('language', '')).replace('-', '_').split('_')[0]
        words = json.loads((Path(__file__).with_name('_spokenWords') / 'silero-input-words.json').read_text(encoding='utf8')).get(language, {}).get('words', {})
        # Mirror the engine's all-or-nothing validation of the existing map.
        if not all(value and set(value) <= symbols for value in words.values()):
            return frozenset()
        return frozenset(words)
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()


def latin_segments(text, voice, base_voice, voices, *, character_mode=False):
    """Return (voice, exact text) pairs; None requests the existing eSpeak path.

    Combining marks stay with their grapheme. Neutral characters between Latin
    runs stay in the same request, as do adjoining identifier digits. Native
    letters and their marks are never assigned to the Latin fallback.
    Explicit spelling may retain an exact verified canonical letter even when
    its ordinary lowercase form is outside the literal acoustic alphabet.
    This request-local capability never changes ordinary reading or input text.
    """
    if supports_latin(voice) or not _LATIN.search(text):
        return [(voice, text)]
    matches = list(_GRAPHEME.finditer(text))
    units = [match[0] for match in matches]
    native_latin = getattr(voice, 'native_latin_letters', frozenset())
    native_words = getattr(voice, 'native_input_words', frozenset())
    canonical_spelling = frozenset()
    if character_mode and getattr(voice, 'language', '') == 'az':
        from ._spokenWords.azerbaijani_cis_routing import spelling_units
        canonical_spelling = spelling_units(getattr(voice, 'metadata', {}), voice.language)
    protected = {position for word in regex.finditer(r'[^\W\d_]+', text)
                 if word[0].lower() in native_words for position in range(word.start(), word.end())}
    kinds = [0 if match.start() in protected or unit in canonical_spelling
             or (_LATIN.search(unit) and all(ch in native_latin for ch in unit.lower()))
             else 1 if _LATIN.search(unit) else 0 if _LETTER.search(unit) else None for match, unit in zip(matches, units)]
    if native_latin and getattr(voice, 'metadata', {}).get('catalog_id') == TURKISH_COMMON_VOICE:
        # Keep an unsupported word together instead of changing voices mid-word.
        turkish_kinds = {}
        for word in _LATIN_WORD.finditer(text):
            needs_fallback = any(ch not in native_latin for ch in turkish_graphemes(word[0]).lower())
            turkish_kinds.update(dict.fromkeys(range(word.start(), word.end()), int(needs_fallback)))
        kinds = [turkish_kinds.get(match.start(), kind) for match, kind in zip(matches, kinds)]
    index = 0
    while index < len(units):
        if kinds[index] is not None:
            index += 1
            continue
        end = index + 1
        while end < len(units) and kinds[end] is None:
            end += 1
        left = kinds[index - 1] if index else None
        right = kinds[end] if end < len(units) else None
        kinds[index:end] = [int(left == right == 1)] * (end - index)
        if left == 1:
            for position in range(index, end):
                if any(ch.isspace() for ch in units[position]):
                    break
                kinds[position] = 1
        if right == 1:
            for position in range(end - 1, index - 1, -1):
                if any(ch.isspace() for ch in units[position]):
                    break
                kinds[position] = 1
        index = end
    other = latin_voice(voices, base_voice)
    result = []
    current = []
    current_target = None
    for unit, kind in zip(units, kinds):
        target = other if kind else voice
        if current and target is not current_target:
            result.append((current_target, "".join(current)))
            current = []
        current_target = target
        current.append(unit)
    if current:
        result.append((current_target, "".join(current)))
    return result


def _fallback_words_available(raw, language, *, character_mode):
    """A language tag alone is not proof of localized names or digit coverage."""
    from . import _spokenWords
    if not isinstance(language,str) or not regex.fullmatch(r'[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*',language):
        return False
    try:
        if character_mode:
            packet=_spokenWords.character_packet(raw,language)
            return bool(packet) and all(words is not None and kind not in (
                'unexpanded_digit', 'native_reading_policy', 'bundled_native_explicit_character_sound')
                and not any(ch.isdecimal() for ch in words) for _,words,kind in packet)
        return not any(ch.isdecimal() for ch in _spokenWords.basic(raw,language))
    except (ValueError,TypeError,LookupError,OverflowError,NotImplementedError):
        return False


def _africa_fallback(raw, original, base_voice, voices, interface_language, factory, *, character_mode):
    """Prefer the user's UI language,then the established English safety net.

    Return the selected temporary/installed voice without loading a model or
    changing settings. None asks the driver for its ordinary English eSpeak.
    """
    from . import _spokenWords
    candidates=[];seen=set()
    for candidate in (base_voice,*voices):
        if id(candidate) not in seen:
            candidates.append(candidate);seen.add(id(candidate))
    locales=[interface_language]
    if isinstance(interface_language,str):
        base=interface_language.replace('-','_').split('_',1)[0]
        if base!=interface_language:locales.append(base)
    for language in locales:
        if not _fallback_words_available(raw,language,character_mode=character_mode):continue
        # Do not route a missing short item into another Africa variant with
        # the same short-item limitation,or an unrelated Latin-capable voice.
        root=language.replace('-','_').split('_',1)[0].casefold()
        capable=[v for v in candidates if supports_latin(v)
                 and getattr(v,'metadata',{}).get('pocket_family')!='africa'
                 and str(getattr(v,'language','')).replace('-','_').split('_',1)[0].casefold()==root
                 and _fallback_words_available(raw,v.language,character_mode=character_mode)]
        selected=(select_voice_for_language(capable,base_voice if any(v is base_voice for v in capable) else capable[0],language)
                  if capable else None)
        if selected is not None:return selected
        if callable(factory) and _spokenWords.locale_code(language)!='en':
            selected=factory(language,original)
            if selected is not None:return selected
    english=[v for v in candidates if supports_latin(v)
             and _spokenWords.locale_code(getattr(v,'language',''))=='en']
    return english[0] if english else None


def input_segments(text, voice, base_voice, voices, *, character_mode=False,
                   interface_language=None, fallback_voice_factory=None,
                   dictionary_literal=False):
    """Retain native coverage; fill African gaps in the user's UI language.

    A verified native digit always wins. This limited Silero route covers only
    missing entries in the explicit partial-digit table, never a guessed native
    translation or a generic substitution for another frontend error.
    """
    from . import _spokenWords
    from . import african_numbers
    from .fixed_digit_clips import request_token, AUDIO_ONLY_LANGUAGES
    from . import fixed_letter_clips
    from .apptor_g2p_input import requires_owned_words as apptor_requires_owned_words
    metadata=getattr(voice,'metadata',{})
    if (dictionary_literal and not character_mode
            and (metadata.get('catalog_id'),metadata.get('pipeline'),metadata.get('model_revision'))in(
                ('apptor-tiny-tts-at','apptor_at_onnx','apptor-at-3571b07-sonata1'),
                ('erdapfel-apptor','erdapfel_apptor_onnx','erdapfel-61e7738f-apptor3571b07-v1'))
            and metadata.get('language')=='de_AT'
            and apptor_requires_owned_words(text)):
        # Only affirmative caller-owned raw dictionary labels bypass the normal
        # numeric safety pass. This learned G2P cannot encode raw digits/signs;
        # preserve the exact replacement through a German renderer, not a
        # second dictionary/number conversion or a guessed acoustic token.
        import hashlib
        root=getattr(voice,'location',None)
        if root is None:raise ValueError('Austrian literal fallback needs verified profile')
        path=Path(root)/'model.json'
        expected=(1805,'df90dc8efad9b6aac6b88ae11ceac3b7ff7bb68ed6ccffd665bd3aff10375b88')if metadata['catalog_id']=='erdapfel-apptor'else(987,'d5f41153ab87dfc8ecf151294b168cda82e7179739cb7c95d2e5d4bf39c02f12')
        if (path.stat().st_size,hashlib.sha256(path.read_bytes()).hexdigest())!=expected:
            raise ValueError('Austrian literal fallback model configuration mismatch')
        fallback=fallback_voice_factory('de',voice)if callable(fallback_voice_factory)else None
        if fallback is None or _spokenWords.locale_code(fallback.language)!='de':
            raise ValueError('Austrian literal requires an available German renderer')
        from copy import copy
        literal=copy(fallback);literal._sonata_raw_dictionary_literal=text
        return [(literal,text)]
    if (dictionary_literal and not character_mode
            and metadata.get('catalog_id')=='phoonnx-coqui-it-mai-female'
            and metadata.get('model_revision')=='4055ca2b2632e214def5df7f058138d64ddbf926'
            and metadata.get('language')=='it'
            and metadata.get('phoneme_type')=='graphemes'
            and metadata.get('alphabet')=='unicode'
            and unicodedata.normalize('NFC',text)in ('è','È')):
        # Only an actual same-pass dictionary label owns this literal. The
        # trained alphabet lacks è;do not strip its accent,rename it,guess an
        # acoustic ID,or reinterpret ordinary spelling/prose. Existing Italian
        # renderer receives the exact replacement through its normal helper.
        import hashlib
        root=getattr(voice,'location',None)
        if root is None:raise ValueError('Italian literal fallback requires its verified profile')
        path=Path(root)/metadata.get('model_config','config.json')
        if path.stat().st_size>16384 or hashlib.sha256(path.read_bytes()).hexdigest()!='7d2dcc6463dbd148dba84689eab4b95d58040c7508ef9313d22fbd84f75652c4':
            raise ValueError('Italian literal fallback configuration mismatch')
        fallback=fallback_voice_factory('it',voice)if callable(fallback_voice_factory)else None
        if fallback is None or _spokenWords.locale_code(getattr(fallback,'language',None))!='it':
            raise ValueError('This Italian model cannot represent the literal;Italian renderer is unavailable')
        if getattr(fallback,'properties',{}).get('engine')=='espeak':return [(fallback,text)]
        from copy import copy
        literal=copy(fallback);literal._sonata_raw_dictionary_literal=text
        return [(literal,text)]
    if (dictionary_literal and not character_mode
            and metadata.get('catalog_id')=='phoonnx-coqui-bn-custom-male'
            and metadata.get('model_revision')=='b1ab27e6893a2ebaa05c03c8d549e82af346e35c'
            and metadata.get('language')=='bn'
            and metadata.get('phoneme_type')=='graphemes'and metadata.get('alphabet')=='unicode'
            and text in ('৭','৯','7','9')):
        # Normal spelling/counts already expand to mapped Bengali words. Only
        # an explicitly bound raw dictionary literal needs this same-language
        # route. Never add absent acoustic IDs or re-run the dictionary/number
        # layer to erase the user's replacement.
        import hashlib
        root=getattr(voice,'location',None)
        if root is None:raise ValueError('Bengali literal fallback requires its verified profile')
        path=Path(root)/metadata.get('model_config','config.json')
        if path.stat().st_size>16384 or hashlib.sha256(path.read_bytes()).hexdigest()!='114084295bbec4c553b68caa27d14e36405fbd56e3b505700b17bea8b997d1a0':
            raise ValueError('Bengali literal fallback configuration mismatch')
        fallback=fallback_voice_factory('bn',voice)if callable(fallback_voice_factory)else None
        if fallback is None or _spokenWords.locale_code(getattr(fallback,'language',None))!='bn':
            raise ValueError('This Bengali model cannot represent the literal;Bengali renderer is unavailable')
        # The shared protected-fragment numeric policy still digit-spells;
        # an actual dictionary literal is stronger. Bind only this temporary
        # copy,not the cached language fallback or another source fragment.
        from copy import copy
        literal=copy(fallback)
        literal._sonata_raw_dictionary_literal=text
        return [(literal,text)]
    if getattr(voice, 'metadata', {}).get('pipeline') == 'tiny_voca_onnx':
        # This exact frontend drops digits/unsupported character names. Keep
        # sourced unsigned counts native; route only the unsupported units via
        # the same UI-language/English selector qualified by the private trial.
        def fallback(raw, characters=False):
            return _africa_fallback(raw, voice, base_voice, voices, interface_language,
                                   fallback_voice_factory, character_mode=characters)
        if character_mode:
            result = []
            for raw, words, kind in _spokenWords.character_packet(text, voice.language):
                missing = (words is None or kind in ('unexpanded_digit', 'native_reading_policy')
                           or any(ch.isdecimal() for ch in words))
                result.append((fallback(raw, True) if missing else voice, raw))
            return result
        result = []
        start = 0
        protected = african_numbers.protected_number_positions(text)
        if protected is None:return [(voice,text)]
        for match in _TINY_NUMBER_FIELD.finditer(text):
            if match[0].isdecimal():
                continue
            if match.start() > start:
                result.append((voice, text[start:match.start()]))
            result.append((fallback(match[0]), match[0]))
            start = match.end()
        if start < len(text):
            result.append((voice, text[start:]))
        return result
    # A qualified audio unit owns this exact request before generic missing-
    # number fallback. Do not rescue substrings of prose or split cardinals.
    from .africa_review_readings import standalone_eight
    if not dictionary_literal and standalone_eight(text, getattr(voice, 'metadata', {})) is not None:
        # Exact complete incoming field only. Later preparation speaks the
        # documented generic din word; connected fields keep existing fallback.
        return [(voice, text)]
    if request_token(text, getattr(voice, 'metadata', {})) is not None:
        return [(voice, text)]
    if fixed_letter_clips.request_token(text,getattr(voice,'metadata',{}),character_mode=character_mode) is not None:
        return [(voice,text)]
    if character_mode and _spokenWords.locale_code(voice.language) == 'am':
        from .amharic_character_readings import request
        if request(text, getattr(voice, 'metadata', {}), voice.language, character_mode=True):
            return [(voice, text)]
    native_coqui_revision={
        'phoonnx-coqui-ee-openbible':'f7c9c35482ffdf9e12204a6693029f99a605bee0',
        'phoonnx-coqui-ha-openbible':'d04183ee7b2389c8bad3add8bf5eea63529ca891',
        'phoonnx-coqui-ln-openbible':'46d471ee11714d0a36990cb0bba93fa609ec1e35',
        'phoonnx-coqui-yo-openbible':'4a9e56ae6d0b2bdd021f27f7d87a549539006a56',
        'phoonnx-coqui-tw-akuapem-openbible':'23bb0b6d9b275868c92831883ce7ee21c98035c7',
        'phoonnx-coqui-tw-asante-openbible':'59627f7bdcce396cf1fe2be7e268c35283fb5b3e'}
    finite_coqui_native=(getattr(voice,'metadata',{}).get('catalog_id')in native_coqui_revision
        and getattr(voice,'metadata',{}).get('model_revision')==native_coqui_revision[getattr(voice,'metadata',{}).get('catalog_id')]
        and bool(getattr(voice,'native_latin_letters',())))
    if (finite_coqui_native and not character_mode
            and getattr(voice,'metadata',{}).get('catalog_id')in ('phoonnx-coqui-ln-openbible','phoonnx-coqui-yo-openbible',
                'phoonnx-coqui-tw-akuapem-openbible','phoonnx-coqui-tw-asante-openbible')):
        # This exact declared alphabet/normalizer cannot speak residual digits.
        # Keep the original numeric field and existing single number owner in
        # an already-supported UI/English fallback. Never invent native names,
        # re-run dictionaries,or rewrite prepared native words/ordinary prose.
        result=[];start=0
        for match in _NUMBER_FIELD.finditer(text):
            if _fallback_words_available(match[0],voice.language,character_mode=False):continue
            if match.start()>start:
                result.extend(latin_segments(text[start:match.start()],voice,base_voice,voices))
            target=_africa_fallback(match[0],voice,base_voice,voices,interface_language,
                fallback_voice_factory,character_mode=False)
            result.append((target,match[0]));start=match.end()
        if result:
            if start<len(text):result.extend(latin_segments(text[start:],voice,base_voice,voices))
            return result
    if character_mode and (voice.properties.get('engine') == 'pocket_native' or finite_coqui_native or
            getattr(voice, 'metadata', {}).get('catalog_id') == 'matcha-ghana-nano-twi'):
        # Acoustic Latin support does not imply conventional foreign-letter
        # names exist in the selected language (Greek a/Polish v). Route only
        # unsourced Latin units before expansion; preserve native names/prose.
        candidates = [candidate for candidate in (base_voice, *voices)
                      if supports_latin(candidate) and any(_spokenWords.locale_code(lang) == 'en'
                      for lang in getattr(candidate, 'supported_languages', (getattr(candidate, 'language', ''),)))]
        fallback = candidates[0] if candidates else None
        result = []
        for original, part in latin_segments(text, voice, base_voice, voices):
            if original is None:
                result.append((None, part))
                continue
            for raw, words, kind in _spokenWords.character_packet(part, original.language):
                if fixed_letter_clips.request_token(raw,getattr(original,'metadata',{}),character_mode=True) is not None:
                    # Keep qualified packets distinct from punctuation/prose,
                    # and never merge past the transport's bounded unit count.
                    if (result and result[-1][0] is original
                            and fixed_letter_clips.request_token(result[-1][1]+raw,
                                getattr(original,'metadata',{}),character_mode=True) is not None):
                        result[-1]=(original,result[-1][1]+raw)
                    else:result.append((original,raw))
                    continue
                # New descriptive coverage must not claim ownership of a
                # foreign Latin shortcut previously read by the English voice.
                unsourced = words is None or kind == 'bundled_nvda_character_description'
                numeric_africa=(getattr(original,'metadata',{}).get('pocket_family')=='africa'
                                and any(ch.isdecimal() for ch in raw))
                if numeric_africa and words is not None and any(ch.isdecimal() for ch in words):
                    unsourced=True
                english = _spokenWords.character_packet(raw, 'en') if unsourced and (_LATIN.search(raw) or numeric_africa) else []
                target = fallback if english and all(name is not None for _, name, _ in english) else original
                if (unsourced and getattr(original,'metadata',{}).get('pocket_family')=='africa'
                        and (any(ch.isalpha() for ch in raw) or numeric_africa)):
                    # Native names/clips above always win. Keep untranslated
                    # graphemes intact until the chosen voice expands them.
                    if (_fallback_words_available(raw,interface_language,character_mode=True)
                            or _fallback_words_available(raw,str(interface_language).replace('-','_').split('_',1)[0],character_mode=True)
                            or _fallback_words_available(raw,'en',character_mode=True)):
                        target=_africa_fallback(raw,original,base_voice,voices,interface_language,
                            fallback_voice_factory,character_mode=True)
                if (result and result[-1][0] is target
                        and fixed_letter_clips.request_token(result[-1][1],
                            getattr(target,'metadata',{}),character_mode=True) is None):
                    result[-1] = target, result[-1][1] + raw
                else:
                    result.append((target, raw))
        return result
    if not character_mode and getattr(voice, 'metadata', {}).get('pipeline') == 'vifasttts_onnx':
        from .vifasttts_routing import english_spans
        parts = english_spans(text)
        if any(english for english, _ in parts):
            capable = [candidate for candidate in voices if supports_latin(candidate)
                       and any(_spokenWords.locale_code(lang) == 'en' for lang in
                               getattr(candidate, 'supported_languages', (getattr(candidate, 'language', ''),)))]
            fallback = select_voice_for_language(capable, base_voice, 'en') if capable else None
            return [(fallback if english else voice, part) for english, part in parts]
    result = []
    for target, part in latin_segments(text, voice, base_voice, voices, character_mode=character_mode):
        metadata = getattr(target, 'metadata', {})
        engine = metadata.get('engine') or getattr(target, 'properties', {}).get('engine')
        language = getattr(target, 'language', '')
        code = _spokenWords.locale_code(language)
        table = _spokenWords._DIGITS.get(code) or _spokenWords._PARTIAL_DIGITS.get(code)
        needs_expansion=metadata.get('pocket_family')=='africa' or metadata.get('pipeline')=='ninada_onnx'
        if target is None or (not needs_expansion and (engine != 'silero' or not table or all(value is not None for value in table))):
            result.append((target, part))
            continue
        # Unlike Latin text, an English normalization fallback must not choose
        # a merely Latin-capable French/etc. voice when no English model exists.
        candidates = []
        for candidate in (base_voice, *voices):
            langs = getattr(candidate, 'supported_languages', (getattr(candidate, 'language', ''),))
            if supports_latin(candidate) and any(_spokenWords.locale_code(lang) == 'en' for lang in langs):
                if candidate not in candidates:
                    candidates.append(candidate)
        fallback = candidates[0] if candidates else None
        start = 0
        boundaries = {0, *(match.end() for match in _GRAPHEME.finditer(part))}
        protected = african_numbers.protected_number_positions(part)
        if protected is None:
            result.append((target,part))
            continue
        for match in _NUMBER_FIELD.finditer(part):
            in_resource=any(protected[match.start():match.end()])
            if match.start() not in boundaries or match.end() not in boundaries:
                continue
            fixed=request_token(match[0],metadata) if needs_expansion and not in_resource else None
            if fixed and fixed['language'] in AUDIO_ONLY_LANGUAGES:
                # Same adjacent-field safety contract as field_at: phonetic
                # counts supply audio, never guessed orthographic prose.
                adjacent=(part[match.start()-1] if match.start() else '',
                          part[match.end()] if match.end()<len(part) else '')
                if not any(c and (c.isalnum() or unicodedata.category(c).startswith('M')
                                  or c in '_$€£¥%‰\u200c\u200d') for c in adjacent):
                    if match.start()>start:result.append((target,part[start:match.start()]))
                    end=match.end()
                    if end<len(part) and part[end] in '.!?,;:…' and end+1 in boundaries:end+=1
                    result.append((target,part[match.start():end]))
                    start=end
                    continue
            if needs_expansion:
                try:
                    native=None if in_resource else african_numbers.field_at(part,match.start(),match.end(),metadata)
                    prepared=_spokenWords.basic(native or match[0],language,
                        **({'numbers':False} if in_resource else {}))
                    if code=='sa' and text!=match[0]:
                        # The Sanskrit finite provider owns only a whole
                        # original field. Extracting a numeral from prose or
                        # a Latin/native split does not grant that ownership.
                        prepared=match[0]
                except Exception:
                    prepared=match[0]
                if not any(ch.isdecimal() for ch in prepared):
                    continue
            elif not any(ch.isdecimal() and table[unicodedata.decimal(ch)] is None for ch in match[0]):
                continue
            if match.start() > start:
                result.append((target, part[start:match.start()]))
            end = match.end()
            # Keep terminal punctuation/closing delimiters with the number
            # whose intonation they control. Otherwise a numeric language
            # fallback leaves a punctuation-only native request, mistaken for
            # explicit character speech. Never drop punctuation, consume native
            # letters/signs, or split an attached mark/variation sequence.
            while (end < len(part) and part[end] in '.,;:!?…،؛؟।॥"\'’”)]}»›'
                   and end + 1 in boundaries):
                end += 1
            numeric_fallback=fallback
            if metadata.get('pocket_family')=='africa':
                numeric_fallback=_africa_fallback(part[match.start():end],target,base_voice,voices,
                    interface_language,fallback_voice_factory,character_mode=False)
            result.append((numeric_fallback, part[match.start():end]))
            start = end
        if start < len(part):
            result.append((target, part[start:]))
    return result


def split_numeric_context(text, segments, *, character_mode=False):
    """Carry protected numeric ownership across actual voice boundaries.

    Exact text and target voices are retained. Only a protected token cut by
    routing gets the flag; whole resources keep the existing central policy.
    Explicit spelling is a separate caller-owned path, not prose inference.
    """
    from .african_numbers import protected_number_positions
    if character_mode:
        return [(voice,part,False) for voice,part in segments]
    protected=protected_number_positions(text)
    if protected is None or not any(protected):
        return [(voice,part,False) for voice,part in segments]
    # Do not infer offsets from a transformed or non-conserving plan.
    if ''.join(part for _,part in segments)!=text:
        return [(voice,part,False) for voice,part in segments]
    cuts=set();offset=0
    for index,(voice,part) in enumerate(segments):
        if index and voice is not segments[index-1][0]:cuts.add(offset)
        offset+=len(part)
    flagged=bytearray(len(text));start=0
    while start<len(text):
        if not protected[start]:start+=1;continue
        end=start+1
        while end<len(text) and protected[end]:end+=1
        if any(start<cut<end for cut in cuts):flagged[start:end]=b'\1'*(end-start)
        start=end
    result=[];offset=0
    for voice,part in segments:
        start=0
        while start<len(part):
            flag=bool(flagged[offset+start]);end=start+1
            while end<len(part) and bool(flagged[offset+end])==flag:end+=1
            result.append((voice,part[start:end],flag));start=end
        offset+=len(part)
    return result
