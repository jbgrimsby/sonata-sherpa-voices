"""Owned request-local speech during a model update;never a manual selector.

Do not use Voice/Variant/Speaker setters here:they persist selection history.
The Manager owns the directory lease and the later fresh-driver restoration.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Scope:
    root: Path
    token: object
    voice: object


def primary(language):
    return str(language or '').replace('_','-').split('-')[0].casefold()


def references(root, base, value):
    """Reject declared cross-profile dependencies inside the updating tree."""
    if isinstance(value, dict):
        return any(references(root, base, item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(references(root, base, item) for item in value)
    if isinstance(value, str) and '://' not in value:
        try:
            return (base/value).resolve().is_relative_to(root)
        except (OSError, ValueError):
            return True
    return False


def eligible(driver, root):
    root = Path(root).resolve()
    language = primary(driver.tts.speech_options.voice.language)
    result = []
    seen = set()
    target_keys=set()
    target_ids=set()
    for voice in driver.voices:
        if getattr(voice,'location',None) is not None and Path(voice.location).resolve().is_relative_to(root):
            target_keys.add(voice.key)
            target_ids.update(value for name in ('id','catalog_id')
                              if (value:=getattr(voice,'metadata',{}).get(name)))
    for voice in driver.voices:
        folder = getattr(voice,'location',None)
        if folder is None:
            continue
        folder = Path(folder).resolve()
        if (folder in seen or folder.is_relative_to(root) or voice.key in target_keys
                or any(getattr(voice,'metadata',{}).get(name) in target_ids for name in ('id','catalog_id'))):
            continue
        if language not in {primary(tag) for tag in getattr(voice,'supported_languages',(voice.language,))}:
            continue
        name = getattr(voice,'config_name','voice.json')
        if (not (folder/name).is_file() or references(root,folder,name)
                or references(root,folder,getattr(voice,'metadata',{}))):
            continue
        seen.add(folder)
        result.append(voice)
    # Prefer the qualified compact English renderers and ordinary Piper over
    # potentially much larger installed alternatives. No weights are scanned,
    # acquired or synthesized to choose one. Activation failure uses NVDA's
    # already-qualified native fallback rather than probing every installed model.
    def rank(voice):
        pipeline=getattr(voice,'metadata',{}).get('pipeline','')
        priority=0 if pipeline=='kale_nano_onnx' else 1 if pipeline=='kale_tiny_onnx' else 2 if voice.properties.get('engine')=='vits' else 3
        return (priority,str(voice.location).casefold(),voice.key)
    return sorted(result,key=rank)


def activate(driver, root, token, client):
    if getattr(driver,'_model_update_speech',None) is not None:
        raise RuntimeError('This Sonata driver already owns temporary update speech')
    root=Path(root).resolve()
    if not client.owns_model_update(token,root):
        raise RuntimeError('Temporary speech requires its exact model-update lease')
    try:
        choices=eligible(driver,root)
        if not choices:
            return False
        voice=choices[0]
        client.initialize().result()
        voice.load()
        if client._active_voice_info is None or client._active_voice_info.voice_id!=voice.remote_id:
            raise RuntimeError('Temporary Sonata model identity was not acknowledged')
    except Exception:
        # No scope or manual preferences have been changed. The Manager can
        # terminate this driver normally and use OneCore/eSpeak instead.
        return False
    driver._model_update_speech=Scope(root,token,voice)
    return True


def deactivate(driver, token):
    scope=getattr(driver,'_model_update_speech',None)
    if scope is None:
        return False
    if scope.token is not token:
        raise RuntimeError('Temporary speech belongs to a different model update')
    driver.cancel()
    del driver._model_update_speech
    return True


@contextmanager
def synthesis_context(driver, client):
    scope=driver._model_update_speech
    if not client.owns_model_update(scope.token,scope.root):
        raise RuntimeError('Temporary Sonata speech lost its model-update owner')
    manual=driver.tts.speech_options.voice
    if Path(manual.location).resolve()!=scope.root:
        # A deliberate new manual selection wins immediately.
        yield
        return
    original=driver.tts.speech_options
    original_voices=driver.voices
    original_tts_voices=driver.tts.voices
    try:
        scope.voice.load()
        options=original.copy()
        options.voice=scope.voice
        options._speaker=scope.voice.speaker
        driver.tts.speech_options=options
        # Automatic language routing must not reintroduce the model being
        # replaced. Providers capture their own options during this synchronous
        # planning call;manual getters/settings return to the originals after it.
        usable=[v for v in original_voices if getattr(v,'location',None) is None
                or not Path(v.location).resolve().is_relative_to(scope.root)]
        driver.voices=usable
        driver.tts.voices=usable
        yield
    finally:
        driver.tts.speech_options=original
        driver.voices=original_voices
        driver.tts.voices=original_tts_voices
