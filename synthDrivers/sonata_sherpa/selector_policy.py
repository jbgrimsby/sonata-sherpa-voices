"""Model-line selectors and shared-speaker transfer; no inference or UI hooks.

Language-specific Pocket lines are never merged by engine name. Kale's accent
profiles remain real helper routes, but are not user-facing language variants.
An exact bank/native speaker identity, not a display-name guess, follows sizes.
"""
from functools import lru_cache
import hashlib
import json
import logging
from pathlib import Path
import re
from . import tuga_profile

KALE='kale-english'
PHONON='phonon-english'
_KALE={'kale-tts-1-nano-en-int8':'nano','kale-tts-1-tiny-en-int8':'tiny'}
_PHONON={'phonon-31m-english-q8':'31m','phonon-4p5m-english-q8':'4p5m',
         'phonon-6p8m-english-q8':'6p8m','phonon-13p3m-english-q8':'13p3m'}
_SEPARATE={'vits-melo-tts-en':('vits-melo-tts','en','Melo English'),
           'vits-melo-tts-zh_en':('vits-melo-tts','zh_en','Melo Chinese-English')}
# Preserve distinct old IDs for unqualified/different Tuga files. Exact hash-
# bound shared graph/config/style profiles override these below,not labels.
_SEPARATE.update({'phoonnx-tuga-kokoro-pt-'+s:('phoonnx-tuga-kokoro-pt',s,'Tuga Kokoro '+s.title())
                  for s in ('tuga','alex','santa','adam')})


def quality_id(m):
    return re.sub(r'[^a-z0-9]+','-',str(m.get('quality','Default')).casefold()).strip('-') or 'default'


def metadata(m,key,name,language):
    catalog=m.get('catalog_id',key)
    if catalog in ('mesm-heart-v2g','mesm-heart-v2f','mesm-heart-v2f_lite') and m.get('engine')=='kokoro_misaki':
        from sonata_mesm_tts import REVISION
        if m.get('mesm_revision')==REVISION:
            variant=catalog.removeprefix('mesm-heart-')
            return 'mesm-heart-english','Mesm Heart',variant,{'v2g':'v2g (2.91M)','v2f':'v2f (4.10M)','v2f_lite':'v2f lite (3.25M)'}[variant]
    if tuga_profile.bank(m):return tuga_profile.FAMILY,'Tuga Kokoro Portuguese','fp32','FP32'
    if catalog in _KALE and m.get('pipeline') in ('kale_nano_onnx','kale_tiny_onnx'):
        size=_KALE[catalog];return KALE,'Kale English',size,size.title()
    if catalog in _PHONON and m.get('pipeline') in ('phonon_native','phonon_compact_native','phonon_public_native'):
        size=_PHONON[catalog];return PHONON,'Phonon English',size,size.replace('p','.').upper()
    if catalog in _SEPARATE:
        return catalog,_SEPARATE[catalog][2],quality_id(m),str(m.get('quality','Default'))
    return None


def legacy_voice(voices,value,variant=None,preferred=None):
    """Exact old model/family aliases, never an engine-wide prefix match."""
    tuga=[v for v in voices if tuga_profile.bank(v.metadata) and
        (value in (v.key,v.metadata.get('catalog_id')) or
         value==tuga_profile.FAMILY and variant==tuga_profile.bank(v.metadata))]
    if tuga:return tuga[0]
    candidates=[v for v in voices if v.metadata.get('catalog_id') in (*_KALE,*_PHONON)
                and value in (v.key,v.metadata.get('catalog_id'))]
    candidates.extend(v for v in voices if v.metadata.get('catalog_id') in _SEPARATE and
        value==_SEPARATE[v.metadata['catalog_id']][0] and
        (variant is None or variant==_SEPARATE[v.metadata['catalog_id']][1]))
    if variant is None and preferred in candidates:return preferred
    return next((v for v in candidates if v.metadata.get('kale_variant')==variant),
                candidates[0] if candidates else None)


def variant_id(voice,value):
    if tuga_profile.bank(voice.metadata) and value in (*tuga_profile.BANKS,'european-portuguese'):return 'fp32'
    if voice.family_key==KALE and value in ('us','gb'):return voice.variant_key
    old=quality_id(voice.metadata)
    if voice.family_key==PHONON and value==old:return voice.variant_key
    prior=_SEPARATE.get(voice.metadata.get('catalog_id'))
    if prior and value==prior[1]:return voice.variant_key
    return value


@lru_cache(maxsize=256)
def _bank_hash(path,size,mtime):
    with Path(path).open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()


def names(voice):
    if hasattr(voice,'speaker_names'):return voice.speaker_names
    return list(voice.metadata.get('speakers',{}).values())


def identity(voice,name):
    """Identity must be meaningful for this declared model line."""
    m=getattr(voice,'metadata',{})
    if tuga_profile.bank(m) and name==tuga_profile.label(m):
        return 'tuga-bank-'+tuga_profile.BANKS[tuga_profile.bank(m)][2]
    if m.get('engine')=='silero':return None  # Full artifact/language IDs own this.
    if m.get('engine')=='pocket_native':
        matches=[path for i,path in getattr(voice,'_pocket_bank_paths',{}).items()
                 if getattr(voice,'speakers',{}).get(i)==name]
        if len(matches)!=1:return None
        path=Path(matches[0]).resolve();stat=path.stat()
        return 'pocket-bank-'+_bank_hash(str(path),stat.st_size,stat.st_mtime_ns)
    if hasattr(voice,'_phonon_choices'):
        if name in voice._phonon_choices and name.startswith('phonon-bank-'):return name
        # Exact bundled 31M default is the public Reuben bank, not a generic
        # "Default" label shared with another model's different default.
        if name=='Default voice' and m.get('model_revision')=='phonon-31m-92741c5b-q8-v1':
            return 'phonon-bank-dc537478eaadc1a5257fcda2e3501ab81e14c111a5d95a5838f350db2afd0f1a'
        return None
    table=m.get('speakers',{})
    if not isinstance(table,dict) or not table:table=getattr(voice,'speakers',{})
    if not isinstance(table,dict):return None
    ids=[str(i) for i,label in table.items() if label==name]
    if len(ids)!=1:return None
    helper=ids[0];native=m.get('native_voice_ids',{}).get(helper)
    if m.get('pipeline')=='phonon_public_native' and native and native.startswith('bank-'):
        return 'phonon-'+native
    if voice.family_key==PHONON:return None  # Built-in labels alone aren't a bank.
    if native is not None:return json.dumps([voice.family_key,'native',native])
    from sonata_kokoro11_speakers import saved_speaker_id
    saved = saved_speaker_id(m, getattr(voice, 'location', None), name)
    return json.dumps([voice.family_key,'declared',saved or helper,name])


def profiles(driver,voice):
    if voice.family_key not in (KALE,tuga_profile.FAMILY):return [voice]
    return [v for v in driver._family_map[voice.family_key] if v.variant_key==voice.variant_key]


def matching(driver,voice,wanted):
    if not wanted:return None
    for candidate in profiles(driver,voice):
        for name in names(candidate):
            if identity(candidate,name)==wanted:return candidate,name
    return None


def saved_name(configuration,voice,family_config):
    from .voice_grouping import saved_variant_speaker
    # NVDA AggregatedSection iterates keys but has no keys() mapping method.
    # dict(section) therefore treats setting names as key/value sequences.
    legacy=dict(family_config.items())
    if legacy.get('speaker_identity'):legacy.pop('speaker',None)
    value=saved_variant_speaker(configuration,voice,legacy)
    if value is not None:return speaker_alias(voice,value)
    # Read the former per-model family section once; retain it for rollback.
    catalog=voice.metadata.get('catalog_id')
    old=configuration[catalog] if catalog in configuration and catalog!=voice.family_key else {}
    return speaker_alias(voice,old.get('speaker'))


def speaker_alias(voice,value):
    if value=='Default speaker' and tuga_profile.bank(voice.metadata):return tuga_profile.label(voice.metadata)
    return value


def remember(configuration,voice):
    family=configuration.setdefault(voice.family_key,{})
    family['variant']=voice.variant_key;family['profile']=voice.key
    family['speaker']=voice.speaker
    value=identity(voice,voice.speaker)
    if value:family['speaker_identity']=value
    else:family.pop('speaker_identity',None)


def select_variant(driver,value,configuration):
    from . import silero_selection
    from .voice_grouping import saved_variant_id
    previous=driver.tts.speech_options.voice
    family=driver.voice;voices=driver._family_map.get(family,())
    old_tuga=next((v for v in voices if tuga_profile.bank(v.metadata)==value),None) if value in tuga_profile.BANKS else None
    if previous.family_key==family:value=variant_id(previous,value)
    value=saved_variant_id(family,value)
    group=[v for v in voices if v.variant_key==value]
    if not group:group=list(voices[:1])
    if not group:return None
    state=configuration.setdefault(family,{})
    exact=getattr(driver,'_selector_exact_entry',None) or state.get('profile')
    target=old_tuga or next((v for v in group if v.key==exact),group[0])
    same=previous.family_key==family
    shared=identity(previous,driver.tts.speaker) if same else None
    # Only a real variant change carries the outgoing choice. Returning to a
    # Voice/profile restores that Voice's saved choice, not a foreign label.
    carry=shared if same and previous.variant_key!=target.variant_key else state.get('speaker_identity')
    if getattr(driver,'_selector_exact_entry',None) or old_tuga:
        from sonata_kokoro11_speakers import known_chinese_profile
        # The same installed profile may be reached through its former voice ID.
        # That still owns its saved bank, including a pre-correction identity.
        carry = (state.get('speaker_identity') if state.get('profile') == target.key
                 and known_chinese_profile(target.metadata, getattr(target, 'location', None))
                 else None)
    driver.tts.voice=target.key
    if silero_selection.is_silero(target):
        saved=silero_selection.saved_speaker(configuration,target,legacy=True)
        if saved in target.speaker_names:driver.tts.speaker=saved
        state['variant']=target.variant_key
        silero_selection.remember(configuration,target)
        return target
    found=None if old_tuga else matching(driver,target,carry)
    if found is None:
        saved=saved_name(configuration,target,state)
        from sonata_kokoro11_speakers import REMOVED_NAME, removed_speaker
        removed_identity=json.dumps([family,'declared','11',REMOVED_NAME])
        if carry == removed_identity or saved == REMOVED_NAME:
            if (REMOVED_NAME not in names(target)
                    and removed_speaker(target.metadata, target.location, REMOVED_NAME)):
                logging.getLogger(__name__).warning(
                    "Saved Kokoro 1.1 speaker %s is absent from the model; "
                    "the saved choice was retained.", REMOVED_NAME)
                return target
        found=next(((v,saved) for v in profiles(driver,target) if saved in names(v)),None)
    if found is not None:
        selected,speaker=found
        if selected is not target:driver.tts.voice=selected.key;target=selected
        driver.tts.speaker=speaker
    remember(configuration,target)
    return target


def speaker_route(driver,name):
    current=driver.tts.speech_options.voice
    if current.family_key not in (KALE,tuga_profile.FAMILY):return
    target=next((v for v in profiles(driver,current) if name in names(v)),None)
    if target is not None and target is not current:
        driver.tts.voice=target.key
        driver._sync_stock_compat()
        driver._player=driver._get_or_create_player(target.sample_rate)


def available_speakers(driver):
    current=driver.tts.speech_options.voice
    if current.family_key not in (KALE,tuga_profile.FAMILY):return None
    return {name:name for v in profiles(driver,current) for name in names(v)}
