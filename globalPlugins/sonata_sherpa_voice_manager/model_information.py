"""User-facing model descriptions only; never installer/runtime policy.

Do not expose a raw catalog dictionary as Details. Unknown future fields may
contain paths, downloads, checksums or implementation settings. Full legal
notices remain intact; curated text is not a replacement licence grant.
"""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[2]
DATA = json.loads((ROOT/'resources/model-user-information.json').read_text('utf8'))
UNKNOWN_TERMS = ('The saved catalog information does not specify the model-weight terms. '
                 'Read the model card and included notices before commercial use or redistribution; '
                 "Sonata's software licence does not grant rights to every downloaded model.")


def licence_explanation(value):
    """Keep the declaration intact; explain CC shorthand,not new permissions."""
    if not isinstance(value,str):return value
    short=re.sub(r'[-\s]+','',value).upper()
    extra=[]
    if 'CCBYNC'in short and not re.search(r'non[- ]?commercial',value,re.I):
        extra.append('Noncommercial use and attribution are required for the CC BY-NC material identified above.')
    if any(v in short for v in ('CCBYSA','CCBYNCSA')) and not re.search(r'share[- ]?alike',value,re.I):
        extra.append('Shared adaptations of the CC share-alike material must retain the required attribution and share-alike licence.')
    if any(v in short for v in ('CCBYND','CCBYNCND')) and not re.search(r'no[- ]?derivative',value,re.I):
        extra.append('NoDerivatives: this licence does not permit sharing adaptations of the licensed material.')
    if 'CCBY'in short and 'attribu'not in value.casefold()and not any('attribu'in s for s in extra):
        extra.append('Keep the required attribution, licence and change notices when sharing the CC BY material identified above.')
    if extra:extra.append('Read the complete component licences and notices; this summary does not replace them.')
    return value+('\n'+' '.join(extra)if extra else'')


def information(item, known=()):
    """Return display fields without editing the offer or installed profile.

    An installed old revision must not inherit a different revision's terms.
    No network request, model import, filesystem discovery or speech occurs.
    """
    config = item.get('config') or {}
    identity = item.get('id') or config.get('catalog_id') or config.get('id')
    saved = dict(config)
    saved.update({k:v for k,v in item.items() if k != 'config' and v not in (None, '')})
    compatible = not config
    for candidate in known:
        if candidate.get('id') != identity:
            continue
        old = config.get('model_revision')
        new = candidate.get('model_revision')
        compatible = not config or bool(old and new and old == new)
        if compatible:
            for key in ('license', 'source', 'notes', 'limitations', 'voice_cloning', 'model_card_url'):
                if not saved.get(key) and candidate.get(key) is not None:
                    saved[key] = candidate[key]
        break
    curated = DATA['models'].get(identity, {}) if compatible else {}
    result = {k:saved[k] for k in ('name', 'language', 'engine', 'speakers') if saved.get(k) not in (None, '')}
    result['source'] = curated.get('source') or saved.get('source')
    result['license'] = curated.get('license') or saved.get('license') or UNKNOWN_TERMS
    if compatible and identity in DATA['openbible_models']:
        result['license'] = DATA['families']['openbible_license']
    if compatible and saved.get('glowtts_native') and 'model weight license not declared in the pinned catalog'in str(result['license']):
        result['license'] = ('Terms vary by voice. The saved catalog does not identify the applicable model-weight licence; '
            'consult the publisher\'s per-voice provenance table and included model/vocoder notices before commercial use or redistribution. '
            'The Phoonnx runtime is Apache-2.0; that is not a blanket licence for its speech models.')
        result['source'] = 'Phoonnx GlowTTS; https://huggingface.co/Phoonnx/phoonnx-glowtts'
        if saved.get('voice_id'):result['source']+='\nPublisher voice entry: '+str(saved['voice_id'])
    result['notes'] = curated.get('notes')
    if result['notes'] is None:
        result['notes'] = saved.get('limitations') or saved.get('notes') or saved.get('description')
    # These families already have a shared user contract rather than repeated
    # copies of implementation notes in each offer.
    if compatible and str(identity).startswith('mesm-'):
        result['notes'] = DATA['families']['mesm']
    if compatible and str(identity).startswith('linnet-04-'):
        result['notes'] = DATA['families']['linnet']
    if compatible and str(identity).startswith('kokoro-multi-lang-v1_') and not saved.get('license'):
        version = '1.1' if str(identity).startswith('kokoro-multi-lang-v1_1-') else '1.0'
        result['license'] = 'Publisher-declared Apache-2.0. Keep the licence and required notices with redistributed copies. Voices and any separately supplied recordings retain their accompanying notices.'
        result['source'] = 'Kokoro '+version+' by hexgrad; sherpa-onnx conversion. https://huggingface.co/hexgrad/Kokoro-82M'+('-v1.1-zh' if version == '1.1' else '')
    card = curated.get('model_card_url') or saved.get('model_card_url')
    # These are source notices,not verified archive grants. Never replace an
    # installed profile's terms or a separately pinned/revised offer's notices.
    piper_key = saved.get('piper_key')
    notice = DATA.get('piper_source_notices', {}).get(piper_key, {})
    if (compatible and 'config' not in item and notice and not card
            and not saved.get('license') and not curated.get('license')
            and not saved.get('raw_piper') and not saved.get('model_revision')
            and identity == 'vits-piper-'+str(piper_key)
            and saved.get('url') == notice['archive_url']):
        result['license'] = notice['license']
        card = notice['model_card_url']
        result['source'] = ((str(result['source'])+'\n') if result['source'] else '')+'Upstream source notice; not independent verification of this archive\'s terms.'
    if card:
        result['source'] = (str(result['source'])+'\n' if result['source'] else '')+str(card)
    # Piper archives without retained per-model terms need their own card, not
    # a blanket assumption from the engine's code licence.
    if not saved.get('license') and saved.get('piper_key') and not card:
        key = str(saved['piper_key'])
        parts = key.split('-', 2)
        if len(parts) == 3:
            locale, voice, quality = parts
            from urllib.parse import quote
            url = 'https://huggingface.co/rhasspy/piper-voices/blob/main/'+quote('/'.join((locale.split('_')[0],locale,voice,quality,'MODEL_CARD')),safe='/')
            result['source'] = (str(result['source'])+'\n' if result['source'] else '')+url
    for key in ('license', 'source', 'notes'):
        if not isinstance(result.get(key), (str, type(None))):
            result[key] = UNKNOWN_TERMS if key == 'license' else None
    result['license']=licence_explanation(result['license'])
    return {k:v for k,v in result.items() if v not in (None, '')}
