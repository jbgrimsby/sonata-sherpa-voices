# coding: utf-8
"""Pure language metadata helpers for the downloadable model catalog."""
import json
from pathlib import Path

LANGUAGE_GROUP_NAMES = {
    'dsb': 'Lower Sorbian', 'hsb': 'Upper Sorbian',
    "af": "Afrikaans", "si": "Sinhala", "my": "Burmese",
    "sq": "Albanian", "ar": "Arabic", "hy": "Armenian", "eu": "Basque",
    "be": "Belarusian", "bn": "Bengali", "bg": "Bulgarian", "ca": "Catalan",
    "zh": "Chinese", "cs": "Czech", "da": "Danish", "nl": "Dutch",
    "en": "English", "fa": "Persian", "fi": "Finnish", "fr": "French",
    "gl": "Galician", "ga": "Irish", "ka": "Georgian", "de": "German", "el": "Greek",
    "he": "Hebrew", "hi": "Hindi", "hu": "Hungarian", "is": "Icelandic",
    "id": "Indonesian", "it": "Italian", "ja": "Japanese", "kk": "Kazakh",
    "ko": "Korean", "ku": "Kurmanji Kurdish", "lv": "Latvian",
    "lb": "Luxembourgish", "lt": "Lithuanian", "ml": "Malayalam", "mt": "Maltese", "mr": "Marathi", "ne": "Nepali",
    "no": "Norwegian", "pl": "Polish", "pt": "Portuguese", "ro": "Romanian",
    "ru": "Russian", "sr": "Serbian", "sk": "Slovak", "sl": "Slovenian",
    "es": "Spanish", "sw": "Swahili", "sv": "Swedish", "te": "Telugu",
    "tr": "Turkish", "uk": "Ukrainian", "ur": "Urdu", "vi": "Vietnamese",
    "et": "Estonian", "hr": "Croatian",
    "cy": "Welsh",
    "tw": "Twi",
}

_SILERO_LANGUAGES = Path(__file__).resolve().parents[2] / "resources" / "silero-languages.json"
_AFRICA_LANGUAGES = Path(__file__).resolve().parents[2] / 'resources' / 'africa_tts.json'
for _row in json.loads(_AFRICA_LANGUAGES.read_text(encoding='utf8'))['languages'].values():
    LANGUAGE_GROUP_NAMES.setdefault(_row['language'],_row['name'])
LANGUAGE_GROUP_NAMES.update({
    code: name for code, name in json.loads(_SILERO_LANGUAGES.read_text(encoding="utf-8")).values()
})


def language_groups(item):
    """Return stable base-language filters from codes, never display labels.

    Catalog sources spell regions and separators differently (for example
    ``nl``, ``nl_NL`` and ``nl-BE``). A multilingual model is deliberately
    present in every base-language group it advertises.
    """
    # The sr code is this exact model's frontend, not its recorded languages.
    codes = (['dsb','hsb'] if item.get('id')=='vits-piper-sr_RS-serbski_institut-medium'
             else [item.get("lang")])
    advertised = item.get("languages") or ()
    if isinstance(advertised, str):
        advertised = (advertised,)
    codes.extend(advertised)
    groups = []
    for code in codes:
        base = str(code or "").strip().replace("_", "-").split("-", 1)[0].casefold()
        if not base or base == "und":
            continue
        label = LANGUAGE_GROUP_NAMES.get(base, base)
        if label not in groups:
            groups.append(label)
    if groups:
        return groups
    # Every current catalog entry has a language code. Retain a readable
    # escape hatch for future third-party entries instead of hiding them.
    return [str(item.get("language") or "Unknown").strip()]


def families_for_language(catalog, language, all_languages, family_label):
    """Return only model families available for the selected language."""
    return sorted(
        {
            family_label(item.get("engine"))
            for item in catalog
            if language == all_languages or language in language_groups(item)
        },
        key=str.casefold,
    )
