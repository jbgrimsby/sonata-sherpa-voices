"""Route incompatible Latin spans, without guessing a document's language.

Only established restricted frontend contracts opt in. No model loads, settings
changes, downloads or text expansion occur while planning these speech spans.
"""
import json
from pathlib import Path
import string
import unicodedata

import regex

from .language_switching import select_voice_for_language

_LATIN = regex.compile(r"\p{Script=Latin}")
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
    """Retain native Latin letters from the actual Silero speaker's alphabet.

    Model extension keys use speaker prefixes (aze/uzb), not NVDA language tags
    (az/uz). A native alphabet need not contain all 26 English letters. Inspect
    declarations only; never load weights or invent a transliteration table.
    """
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


def latin_segments(text, voice, base_voice, voices):
    """Return (voice, exact text) pairs; None requests the existing eSpeak path.

    Combining marks stay with their grapheme. Neutral characters between Latin
    runs stay in the same request, as do adjoining identifier digits. Native
    letters and their marks are never assigned to the Latin fallback.
    """
    if supports_latin(voice) or not _LATIN.search(text):
        return [(voice, text)]
    matches = list(_GRAPHEME.finditer(text))
    units = [match[0] for match in matches]
    native_latin = getattr(voice, 'native_latin_letters', frozenset())
    native_words = getattr(voice, 'native_input_words', frozenset())
    protected = {position for word in regex.finditer(r'[^\W\d_]+', text)
                 if word[0].lower() in native_words for position in range(word.start(), word.end())}
    kinds = [0 if match.start() in protected or (_LATIN.search(unit) and all(ch in native_latin for ch in unit.lower()))
             else 1 if _LATIN.search(unit) else 0 if _LETTER.search(unit) else None for match, unit in zip(matches, units)]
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
                   interface_language=None, fallback_voice_factory=None):
    """Retain native coverage; fill African gaps in the user's UI language.

    A verified native digit always wins. This limited Silero route covers only
    missing entries in the explicit partial-digit table, never a guessed native
    translation or a generic substitution for another frontend error.
    """
    from . import _spokenWords
    from . import african_numbers
    from .fixed_digit_clips import request_token, AUDIO_ONLY_LANGUAGES
    from . import fixed_letter_clips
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
    if request_token(text, getattr(voice, 'metadata', {})) is not None:
        return [(voice, text)]
    if fixed_letter_clips.request_token(text,getattr(voice,'metadata',{}),character_mode=character_mode) is not None:
        return [(voice,text)]
    if character_mode and (voice.properties.get('engine') == 'pocket_native' or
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
    for target, part in latin_segments(text, voice, base_voice, voices):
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
        for match in _NUMBER_FIELD.finditer(part):
            if match.start() not in boundaries or match.end() not in boundaries:
                continue
            fixed=request_token(match[0],metadata) if needs_expansion else None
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
                    native=african_numbers.field_at(part,match.start(),match.end(),metadata)
                    prepared=_spokenWords.basic(native or match[0],language)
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
