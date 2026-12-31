"""Main-thread model discovery after Manager promotion, not a synth switch.

Unchanged voice objects remain alive for queued speech and request APIs. An
updated, already-known directory needs a host refresh too: paths alone are not
evidence that cached weights are current. No selector setter or config write.
"""
from collections import OrderedDict
from pathlib import Path


def refresh(driver, discover, client, changed_root=None):
    current = driver.tts.speech_options.voice
    old = {voice.key: voice for voice in driver.voices}
    root = Path(changed_root).resolve() if changed_root is not None else None
    affected = lambda voice: root is not None and Path(voice.location).resolve().is_relative_to(root)
    found = list(discover())
    if len({voice.key for voice in found}) != len(found):
        raise RuntimeError('Duplicate model identities; the current speech selection was retained')
    # A refresh must not silently replace a removed/malformed manual choice.
    # Active removal has its separate, pre-deletion speech transaction.
    selected = next((voice for voice in found if voice.key == current.key
                     and Path(voice.location).resolve() == Path(current.location).resolve()
                     and voice.config_name == current.config_name), None)
    if selected is None:
        raise RuntimeError('The selected model is unavailable; select another installed Sonata model')
    def unchanged(voice):
        previous = old.get(voice.key)
        return (previous is not None and not affected(voice)
                and previous.location == voice.location and previous.config_name == voice.config_name
                and previous.metadata == voice.metadata)
    voices = [old[voice.key] if unchanged(voice) else voice for voice in found]
    selected = next(voice for voice in voices if voice.key == current.key)
    options = driver.tts.speech_options
    next_options = options
    retired = any(affected(voice) for voice in old.values())
    if retired or selected is not current:
        driver.cancel()
        try:
            if retired:
                lease = client.begin_model_update(root)
                client.end_model_update(lease)
                client.initialize().result()
            selected.load()
            selected.speaker = options.speaker
            if selected.speaker != options.speaker:
                raise RuntimeError('The selected speaker is unavailable; no substitute was selected')
            next_options = options.copy()
            next_options.voice = selected
        except Exception:
            # Keep the old maps/settings on failure, and recover their owner
            # when its files still support it. Never claim a refreshed list.
            try:
                client.initialize().result()
                current.load()
                current.speaker = options.speaker
            except Exception:
                pass  # The Manager reports the original refresh failure.
            raise
    families = OrderedDict()
    for voice in voices:
        families.setdefault(voice.family_key, []).append(voice)
    driver.voices = driver.tts.voices = voices
    driver._voice_map = {voice.key: voice for voice in voices}
    driver._family_map = families
    driver.availableLanguages = {language for voice in voices for language in voice.supported_languages}
    driver.tts.speech_options = next_options
    driver.availableVoices = driver._get_valid_voices()
    for name in ('_availableVariants', '_availableSpeakers'):
        driver.__dict__.pop(name, None)
    return len(voices)
