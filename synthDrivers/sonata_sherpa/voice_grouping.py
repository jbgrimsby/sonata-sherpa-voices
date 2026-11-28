"""Narrow Inflect v3 selection aliases and unambiguous Nabra labels.

Pure metadata only: no model imports, configuration writes or language policy.
"""
INFLECT_V3_FAMILY = 'inflect-en-v3'
INFLECT_V3_MODELS = {'inflect-en-' + size + '-v3': size for size in ('atom', 'micro', 'mini')}
NABRA_NAMES = {
    'nabra-82m-ar-v0_1-fp32': 'Nabra 82M Arabic FP32',
    'nabra-82m-arabic-int8': 'Nabra 82M Arabic INT8',
}


def voice_display_name(catalog_id, fallback):
    return NABRA_NAMES.get(catalog_id, fallback)


def legacy_inflect_voice(voices, value):
    """Resolve both former family IDs and underlying model IDs exactly."""
    catalog_id = str(value).removeprefix('catalog-')
    if catalog_id not in INFLECT_V3_MODELS:
        return None
    return next((voice for voice in voices
        if getattr(voice, 'metadata', {}).get('catalog_id') == catalog_id), None)


def saved_variant_id(family, value):
    if family == INFLECT_V3_FAMILY and value in ('atom-v3', 'micro-v3', 'mini-v3'):
        return value[:-3]
    return value


def saved_variant_speaker(configuration, voice, family_config):
    """Keep model-specific choices; recover former per-model family choices."""
    per_model = configuration[voice.key] if voice.key in configuration else {}
    result = per_model.get('speaker', family_config.get('speaker'))
    catalog_id = getattr(voice, 'metadata', {}).get('catalog_id')
    if catalog_id in INFLECT_V3_MODELS and not per_model.get('speaker'):
        former = configuration[catalog_id] if catalog_id in configuration else {}
        if former.get('speaker') is not None:
            result = former['speaker']
    return result
