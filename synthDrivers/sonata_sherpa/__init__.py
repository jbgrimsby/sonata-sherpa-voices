# coding: utf-8

# Copyright (c) 2023 Musharraf Omer
# This file is covered by the GNU General Public License.

from collections import OrderedDict
from contextlib import suppress
from time import perf_counter

import config
import languageHandler
import synthDriverHandler
from autoSettingsUtils.driverSetting import DriverSetting
from nvwave import WavePlayer
from logHandler import log
from speech import sayAll
from speech.commands import (
    BreakCommand,
    IndexCommand,
    LangChangeCommand,
    RateCommand,
    VolumeCommand,
    PitchCommand,
)
from synthDriverHandler import (
    SynthDriver,
    VoiceInfo,
    synthDoneSpeaking,
    synthIndexReached,
)

from . import grpc_client
from . import rate_processing
from ._config import SonataConfig
from .helpers import update_displaied_params_on_voice_change
from .language_switching import select_default_voice_for_family, select_voice_for_language
from .aio import (
    ASYNCIO_EVENT_LOOP,
    CancelledError,
    asyncio_cancel_task,
    asyncio_coroutine_to_concurrent_future,
    run_in_executor,
)
from .tts_system import (
    SonataTextToSpeechSystem,
    EspeakFallbackVoice,
    SpeakerNotFoundError,
    SpeechOptions,
)    

import addonHandler

addonHandler.initTranslation()


_AIO_INITIALIZED = False
_SERVICES_INITIALIZED = False


def _initialize_services():
    """Start Sonata's worker services only after an installed voice is found."""
    global _AIO_INITIALIZED, _SERVICES_INITIALIZED
    if _SERVICES_INITIALIZED:
        return
    if not _AIO_INITIALIZED:
        aio.initialize()
        _AIO_INITIALIZED = True
    grpc_client.initialize().result()
    _SERVICES_INITIALIZED = True


class DoneSpeakingTask:
    __slots__ = ["player", "on_index_reached",]

    def __init__(self, player, onIndexReached):
        self.player = player
        self.on_index_reached = onIndexReached

    async def __call__(self):
        await run_in_executor(self.player.idle)
        await run_in_executor(self.on_index_reached, None)


class IndexReachedTask:
    __slots__ = ["callback", "index_list"]

    def __init__(self, callback, index_list):
        self.callback = callback
        self.index_list = index_list

    async def __call__(self):
        for index in self.index_list:
            await run_in_executor(self.callback, index)


class SpeechTask:
    __slots__ = [
        "task",
        "player",
    ]

    def __init__(self, task, player):
        self.task = task
        self.player = player

    async def __call__(self):
        # Preserve boundaries between NVDA text fragments for helper-side
        # chunking, while removing whitespace that models might vocalize.
        lines = self.task.text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        normalized_lines = [" ".join(line.split()) for line in lines]
        self.task.text = "\n".join(line for line in normalized_lines if line)
        if sayAll.SayAllHandler.isRunning():
            self.task.speech_options.sentence_silence_ms = 50
        voice = self.task.speech_options.voice
        plan = rate_processing.create_plan(
            self.task.speech_options.rate,
            self.task.speech_options.pitch,
            voice.properties.get("engine", "vits"),
        )
        processor = rate_processing.StreamingSonicProcessor(
            voice.sample_rate,
            plan,
        )
        engine = voice.properties.get("engine", "vits")
        startup_target_ms = rate_processing.pocket_startup_buffer_ms(plan, engine)
        startup_audio = bytearray()
        playback_started = startup_target_ms == 0
        first_feed_at = None
        started_at = perf_counter()

        async def feed_processed(processed):
            nonlocal playback_started, first_feed_at
            if not processed:
                return
            if not playback_started:
                startup_audio.extend(processed)
                buffered_ms = len(startup_audio) * 1000 / (voice.sample_rate * 2)
                if buffered_ms < startup_target_ms:
                    return
                processed = bytes(startup_audio)
                startup_audio.clear()
                playback_started = True
            if first_feed_at is None:
                first_feed_at = perf_counter()
            await run_in_executor(feed_func, processed)

        speech_stream = await self.task.generate_audio()
        feed_func = self.player.feed
        completed = False
        try:
            async for wave_samples in speech_stream:
                processed = processor.process(wave_samples)
                await feed_processed(processed)
            tail = processor.finish()
            if tail:
                startup_audio.extend(tail) if not playback_started else None
                if playback_started:
                    await feed_processed(tail)
            if startup_audio:
                playback_started = True
                await feed_processed(bytes(startup_audio))
                startup_audio.clear()
            completed = True
            self.player.sync()
        finally:
            first_feed_ms = (
                -1
                if first_feed_at is None
                else int((first_feed_at - started_at) * 1000)
            )
            log.debug(
                "Sonata final audio timing: %s startupBufferTargetMs=%d firstFeedMs=%d",
                processor.diagnostic(completed),
                startup_target_ms,
                first_feed_ms,
            )


class BreakTask:
    __slots__ = [
        "task",
        "player",
    ]

    def __init__(self, task, player):
        self.task = task
        self.player = player

    async def __call__(self):
        await run_in_executor(self.player.feed, self.task.generate_audio())
        await run_in_executor(self.player.sync)


def SpeakerSetting():
    """Factory function for creating speaker setting."""
    return DriverSetting(
        "speaker",
        # Translators: Label for a setting in voice settings dialog.
        _("&Speaker"),
        availableInSettingsRing=True,
        # Translators: Label for a setting in synth settings ring.
        displayName=_("Speaker"),
    )

def create_wave_player(sample_rate):
    return WavePlayer(
        channels=1,
        samplesPerSec=sample_rate,
        bitsPerSample=16,
        outputDevice=config.conf["audio"]["outputDevice"],
    )


async def _process_speech_sequence(speech_seq):
    for callable in speech_seq:
        try:
            await callable()
        except Exception as e:
            if isinstance(e, CancelledError):
                log.debug("Canceld speech task {callable}", exc_info=True)
            else:
                log.exception(f"Failed to execute speech task {callable}", exc_info=True)
            break


@asyncio_coroutine_to_concurrent_future
async def process_speech(speech_seq):
    speech_task = _process_speech_sequence(speech_seq)
    return ASYNCIO_EVENT_LOOP.create_task(speech_task)



class SynthDriver(synthDriverHandler.SynthDriver):

    supportedSettings = (
        SynthDriver.VoiceSetting(),
        SynthDriver.VariantSetting(),
        SpeakerSetting(),
        SynthDriver.RateSetting(),
        SynthDriver.RateBoostSetting(),
        SynthDriver.VolumeSetting(),
        SynthDriver.PitchSetting(),
    )
    supportedCommands = {
        IndexCommand,
        BreakCommand,
        LangChangeCommand,
        RateCommand,
        VolumeCommand,
        PitchCommand,
    }
    supportedNotifications = {synthIndexReached, synthDoneSpeaking}

    description = _("Sonata Sherpa Voices")
    name = "sonata_sherpa"
    cachePropertiesByDefault = False

    @classmethod
    def check(cls):
        # NVDA imports synthesizer modules while building its synthesizer list.
        # An empty Sonata installation is valid, so do not start the helper or
        # advertise a driver that has nothing it can load.
        try:
            return bool(SonataTextToSpeechSystem.load_piper_voices_from_nvda_config_dir())
        except Exception:
            log.exception("Could not inspect installed Sonata voices")
            return False

    def __init__(self):
        super().__init__()
        self.voices = SonataTextToSpeechSystem.load_piper_voices_from_nvda_config_dir()
        if not self.voices:
            raise RuntimeError("Sonata Sherpa Voices has no installed speech models")
        try:
            _initialize_services()
        except Exception:
            log.exception(
                f"Failed to initialize Sonata services. Synthesizer will not be available.",
                exc_info=True,
            )
            raise
        try:
            sonata_grpc_server_version = grpc_client.check_grpc_server().result()
        except Exception:
            log.exception(
                f"Failed to connect to sonata GRPC server. Synthesizer will not be available.",
                exc_info=True,
            )
            raise
        log.info("Sonata Sherpa Voices sherpa-onnx helper initialized")
        log.info("Connected to Sonata Sherpa Voices helper")
        log.info(f"Sonata Sherpa Voices helper version: {sonata_grpc_server_version}")
        self._current_task = None
        self._rateBoost = False
        rate_processing.set_rate_boost(False)
        family_map = OrderedDict()
        for voice in self.voices:
            family_map.setdefault(voice.family_key, []).append(voice)
        # Merely reading a missing synth section creates an aggregated section
        # and makes NVDA's initSettings think this is not the first load. Leave
        # a fresh profile untouched so NVDA can create the section, attach its
        # normal type specification, and save the defaults itself.
        saved_driver_config = None
        if config.conf["speech"].isSet(self.name):
            saved_driver_config = config.conf["speech"][self.name]
        try:
            if saved_driver_config is None:
                raise KeyError
            voice_key = saved_driver_config["voice"]
            configured_voice = next(
                filter(
                    lambda voice: (
                        voice.key.startswith(voice_key)
                        or voice.family_key == voice_key
                    ),
                    self.voices,
                )
            )
        except (KeyError, StopIteration):
            configured_voice = self.voices[0]
        family_voices = family_map[configured_voice.family_key]
        saved_variant = None
        family_config = (
            SonataConfig[configured_voice.family_key]
            if configured_voice.family_key in SonataConfig
            else {}
        )
        saved_variant = family_config.get("variant")
        if not any(voice.variant_key == saved_variant for voice in family_voices):
            saved_variant = (
                saved_driver_config.get("variant")
                if saved_driver_config is not None
                else None
            )
        configured_voice = select_default_voice_for_family(
            family_voices,
            saved_variant,
            languageHandler.getLanguage(),
        )
        init_speech_options = SpeechOptions(voice=configured_voice)
        self.tts = SonataTextToSpeechSystem(
            self.voices, speech_options=init_speech_options
        )
        self._players = {}
        self._player = self._get_or_create_player(
            self.tts.speech_options.voice.sample_rate
        )
        self.availableLanguages = {
            language
            for voice in self.voices
            for language in voice.supported_languages
        }
        self._voice_map = {v.key: v for v in self.voices}
        self._family_map = family_map
        self.__voice = configured_voice.family_key
        self.availableVoices = self._get_valid_voices()

    def terminate(self):
        self.cancel()
        self.tts.shutdown()
        for player in self._players.values():
            player.close()
        self._players.clear()

    def speak(self, speechSequence):
        with self.tts.create_synthesis_context():
            self._fast_prepare_and_run_speech_task(speechSequence)

    def _fast_prepare_and_run_speech_task(self, speechSequence):
        self.cancel()
        speech_seq = []
        text_list = []
        index_command_list = []
        base_voice = self.tts.speech_options.voice
        active_voice = base_voice

        def flush_text():
            if not text_list:
                return
            speech_seq.append(
                SpeechTask(
                    self.tts.create_speech_provider(
                        "\n".join(text_list),
                        voice=active_voice,
                    ),
                    self._get_player_for_voice(active_voice),
                )
            )
            text_list.clear()

        for item in speechSequence:
            item_type = type(item)
            if item_type is IndexCommand:
                index_command_list.append(item.index)
                continue
            elif item_type is LangChangeCommand:
                flush_text()
                requested_language = item.lang
                if requested_language is None:
                    active_voice = base_voice
                    log.debug(
                        "Sonata automatic language switching restored selected voice %s",
                        base_voice.key,
                    )
                    continue
                matched_voice = select_voice_for_language(
                    self.voices,
                    base_voice,
                    requested_language,
                )
                if matched_voice is None:
                    espeak_voice = EspeakFallbackVoice(
                        requested_language,
                        base_voice,
                    )
                    if espeak_voice.is_available():
                        active_voice = espeak_voice
                        log.debug(
                            "Sonata automatic language switching has no installed "
                            "neural voice for %s; using eSpeak fallback",
                            requested_language,
                        )
                    else:
                        active_voice = base_voice
                        log.warning(
                            "Sonata automatic language switching cannot find "
                            "NVDA's eSpeak engine for %s; using selected voice %s",
                            requested_language,
                            base_voice.key,
                        )
                else:
                    active_voice = matched_voice
                    log.debug(
                        "Sonata automatic language switching: %s -> %s",
                        requested_language,
                        active_voice.key,
                    )
                continue
            elif item_type is str:
                text_list.append(item)
                continue
            flush_text()
            if item_type is BreakCommand:
                player = self._get_player_for_voice(active_voice)
                speech_seq.append(
                    BreakTask(
                        self.tts.create_break_provider(
                            item.time,
                            voice=active_voice,
                        ),
                        player,
                    )
                )
            elif item_type is RateCommand:
                self.tts.rate = item.newValue
            elif item_type is VolumeCommand:
                self.tts.volume = item.newValue
            elif item_type is PitchCommand:
                self.tts.pitch = item.newValue
        flush_text()
        if any(index_command_list):
            speech_seq.append(IndexReachedTask(self._on_index_reached, index_command_list))
        speech_seq.append(
            DoneSpeakingTask(
                self._get_player_for_voice(active_voice),
                self._on_index_reached,
            )
        )
        self._current_task = process_speech(
            speech_seq
        ).result()

    def cancel(self):
        if self._current_task is not None:
            asyncio_cancel_task(self._current_task)
        for player in self._players.values():
            player.stop()

    def pause(self, switch):
        for player in self._players.values():
            player.pause(switch)

    def _on_index_reached(self, index):
        if index is not None:
            synthIndexReached.notify(synth=self, index=index)
        else:
            synthDoneSpeaking.notify(synth=self)

    def _get_or_create_player(self, sample_rate):
        if sample_rate not in self._players:
            self._players[sample_rate] = create_wave_player(sample_rate)
        return self._players[sample_rate]

    def _get_player_for_voice(self, voice):
        # Installed voices are discovered from metadata, but engine-specific
        # properties such as sample rate are initialized by load(). A voice
        # selected temporarily by LangChangeCommand may never have been the
        # user's manual Variant, so initialize it before choosing its player.
        if not hasattr(voice, "sample_rate"):
            voice.load()
        return self._get_or_create_player(voice.sample_rate)

    def _get_rateBoost(self):
        return self._rateBoost

    def _set_rateBoost(self, enable):
        if isinstance(enable, str):
            enable = enable.strip().casefold() in {"1", "true", "yes", "on"}
        else:
            enable = bool(enable)
        if enable != self._rateBoost:
            rate = self.rate
            self._rateBoost = enable
            rate_processing.set_rate_boost(enable)
            self.rate = rate

    def _get_rate(self):
        return int(max(0, min(100, self.tts.rate)))

    def _set_rate(self, value):
        try:
            value = int(float(value))
        except (TypeError, ValueError):
            log.warning("Invalid saved Sonata rate %r; using 50", value)
            value = 50
        self.tts.rate = max(0, min(100, value))

    def _get_volume(self):
        return self.tts.volume

    def _set_volume(self, value):
        try:
            value = int(float(value))
        except (TypeError, ValueError):
            log.warning("Invalid saved Sonata volume %r; using 100", value)
            value = 100
        value = max(0, min(100, value))
        self.tts.volume = value
        for player in self._players.values():
            player.setVolume(all=value / 100)

    def _get_pitch(self):
        return self.tts.pitch

    def _set_pitch(self, value):
        try:
            value = int(float(value))
        except (TypeError, ValueError):
            log.warning("Invalid saved Sonata pitch %r; using 50", value)
            value = 50
        self.tts.pitch = max(0, min(100, value))

    def _get_voice(self):
        return self.__voice

    def _get_length_scale(self):
        factor = 50
        if hasattr(self, "_length_scale_factor"):
            factor = self._length_scale_factor
        elif self.voice in SonataConfig:
            factor = SonataConfig[self.voice].get("length_scale", 50)
            self._length_scale_factor = factor

        return factor

    def _set_length_scale(self, value):
        voice = self.tts.speech_options.voice
        default_length_scale = voice.default_scales.length_scale
        if value == 50:
            self.tts.speech_options.voice.length_scale = default_length_scale
        else:
            self.tts.speech_options.voice.length_scale = max(
                0.1,
                round(self._percentToParam(value, 0.0, default_length_scale * 2), 2),
            )

        self._length_scale_factor = value

    def _get_noise_w(self):
        factor = 50
        if hasattr(self, "_noise_w_factor"):
            factor = self._noise_w_factor
        elif self.voice in SonataConfig:
            factor = SonataConfig[self.voice].get("noise_w", 50)
            self._noise_w_factor = factor

        return factor

    def _set_noise_w(self, value):
        factor = getattr(self, "_noise_w_factor", None)
        if factor and value == factor:
            return

        voice = self.tts.speech_options.voice
        default_noise_w = voice.default_scales.noise_w
        if value == 50:
            self.tts.speech_options.voice.noise_w = default_noise_w
        else:
            self.tts.speech_options.voice.noise_w = max(
                0.1, round(self._percentToParam(value, 0.0, default_noise_w * 3), 2)
            )
        self._noise_w_factor = value

    def _set_voice(self, value):
        # Accept old saved underlying model IDs during the test-build migration.
        if value in self._voice_map:
            old_value = value
            value = self._voice_map[value].family_key
        else:
            old_value = None
        if value not in self.availableVoices:
            value = list(self.availableVoices)[0]
        self.__voice = value
        with suppress(AttributeError):
            del self._availableVariants
        with suppress(AttributeError):
            del self._availableSpeakers
        family_voices = self._family_map[value]
        family_config = SonataConfig[value] if value in SonataConfig else {}
        if old_value:
            variant = self._voice_map[old_value].variant_key
        else:
            saved_variant = family_config.get("variant")
            default_voice = select_default_voice_for_family(
                family_voices,
                saved_variant,
                languageHandler.getLanguage(),
            )
            variant = default_voice.variant_key
        self._set_variant(variant)
        # Update gui if shown
        try:
            update_displaied_params_on_voice_change(self)
        except:
            log.exception("Failed to update Speech GUI", exc_info=True)

    def _get_language(self):
        return self.tts.language

    def _set_language(self, value):
        self.tts.language = value

    def _get_variant(self):
        return self.tts.speech_options.voice.variant_key

    def _set_variant(self, value):
        family_voices = self._family_map.get(self.__voice, ())
        target = next(
            (voice for voice in family_voices if voice.variant_key == value),
            family_voices[0] if family_voices else None,
        )
        if target is None:
            return
        previous_speaker = self.tts.speech_options.voice.speaker
        self.tts.voice = target.key
        family_config = SonataConfig.setdefault(self.voice, {})
        variant_config = SonataConfig[target.key] if target.key in SonataConfig else {}
        saved_speaker = variant_config.get("speaker", family_config.get("speaker"))
        if saved_speaker in target.speaker_names:
            target.speaker = saved_speaker
        elif previous_speaker in target.speaker_names:
            target.speaker = previous_speaker
        family_config["variant"] = target.variant_key
        voice = self.tts.speech_options.voice
        self._player = self._get_or_create_player(voice.sample_rate)
        with suppress(AttributeError):
            del self._availableSpeakers
        try:
            update_displaied_params_on_voice_change(self)
        except Exception:
            log.exception("Failed to update settings after Variant change")

    def _getAvailableVariants(self):
        rv = OrderedDict()
        for voice in self._family_map.get(self.__voice, ()):
            rv[voice.variant_key] = VoiceInfo(
                voice.variant_key,
                voice.variant_name,
                voice.language,
            )
        return rv

    def _get_valid_voices(self):
        all_voices = OrderedDict()
        for family_key, voices in self._family_map.items():
            representative = voices[0]
            languages = []
            for voice in voices:
                for language in voice.supported_languages:
                    display = language.replace("_", "-")
                    if display not in languages:
                        languages.append(display)
            display_name = representative.family_name
            if representative.properties.get("engine") != "supertonic" and languages:
                display_name += f" ({', '.join(languages)})"
            all_voices[family_key] = VoiceInfo(
                family_key,
                display_name,
                representative.language,
            )
        return all_voices

    def _get_speaker(self):
        return self.tts.speaker

    def _set_speaker(self, value):
        try:
            self.tts.speaker = value
            family_config = SonataConfig.setdefault(self.voice, {})
            family_config["speaker"] = value
            SonataConfig.setdefault(self.tts.speech_options.voice.key, {})["speaker"] = value
        except SpeakerNotFoundError:
            family_config = SonataConfig.setdefault(self.voice, {})
            family_config["speaker"] = self.tts.speaker
            SonataConfig.setdefault(
                self.tts.speech_options.voice.key,
                {},
            )["speaker"] = self.tts.speaker

    def _get_availableSpeakers(self):
        return {spk: VoiceInfo(spk, spk, None) for spk in self.tts.get_speakers()}

    def refreshPocketVoices(
        self,
        preferredSpeaker=None,
        excludedPaths=(),
        renamedFromSpeaker=None,
        renamedToSpeaker=None,
    ):
        """Refresh Pocket banks without restarting the synth or reloading its model."""
        voice = self.tts.speech_options.voice
        if voice.properties.get("engine") != "pocket_native":
            return False
        self.cancel()
        voice.refresh_pocket_voices(
            preferred_speaker=preferredSpeaker,
            excluded_paths=excludedPaths,
            renamed_from=renamedFromSpeaker,
            renamed_to=renamedToSpeaker,
        )
        with suppress(AttributeError):
            del self._availableSpeakers
        family_config = SonataConfig.setdefault(self.voice, {})
        family_config["speaker"] = voice.speaker
        SonataConfig.setdefault(voice.key, {})["speaker"] = voice.speaker
        try:
            update_displaied_params_on_voice_change(self)
        except Exception:
            log.exception("Failed to refresh the Pocket speaker settings UI")
        return True
