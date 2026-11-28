# coding: utf-8

# Copyright (c) 2023 Musharraf Omer
# This file is covered by the GNU General Public License.

from collections import OrderedDict
from contextlib import suppress
from copy import copy
from time import perf_counter

import config
import languageHandler
import synthDriverHandler
from autoSettingsUtils.driverSetting import DriverSetting
from nvwave import WavePlayer
from logHandler import log
from speech import sayAll
from speech.commands import (
    CharacterModeCommand,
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
from . import speech_ahead
from . import _spokenWords
from ._spokenWords.uniseg.graphemecluster import grapheme_clusters
from . import text_sanitization
from . import script_routing
from . import fixed_digit_clips
from . import fixed_letter_clips
from . import text_processing
from ._config import SonataConfig
from .helpers import update_displaied_params_on_voice_change
from .language_switching import select_default_voice_for_family, select_voice_for_language
from .voice_grouping import legacy_inflect_voice, saved_variant_id, saved_variant_speaker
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
        if callable(self.player):
            self.player = self.player()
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
        "next_voice",
        "next_speech",
        "ahead_audio",
    ]

    def __init__(self, task, player):
        self.task = task
        self.player = player
        self.next_voice = None
        self.next_speech = None
        self.ahead_audio = None

    def start_ahead(self, epoch):
        lines = self.task.text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.task.text = "\n".join(" ".join(line.split()) for line in lines if line.strip())
        text = self.task.text
        if (self.ahead_audio is not None or not text or len(text) > speech_ahead.MAX_TEXT
                or self.task.speech_options.voice.properties.get("engine") == "espeak"):
            return False
        if sayAll.SayAllHandler.isRunning():
            self.task.speech_options.sentence_silence_ms = 50
        def diagnostic(event, milliseconds):
            log.debug("Sonata speech lookahead: event=%s voice=%s ms=%d",
                      event, self.task.speech_options.voice.key, milliseconds)
        self.ahead_audio = speech_ahead.AheadAudio(self.task, run_in_executor, epoch,
                                                 grpc_client.preparation_epoch, diagnostic)
        return True

    async def close_ahead(self):
        if self.ahead_audio is not None:
            await self.ahead_audio.close()
            self.ahead_audio = None

    async def __call__(self):
        # Preserve boundaries between NVDA text fragments for helper-side
        # chunking, while removing whitespace that models might vocalize.
        lines = self.task.text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        normalized_lines = [" ".join(line.split()) for line in lines]
        self.task.text = "\n".join(line for line in normalized_lines if line)
        # A language-tagged separator has neither speech nor a playback window.
        # Keep its surrounding index/break tasks, but do not activate a model or
        # create a player for the separator itself.
        if not self.task.text:
            return
        voice = self.task.speech_options.voice
        # Queue construction must not activate a future language just to obtain
        # its sample rate. Resolve the actual model/player only at execution.
        if self.ahead_audio is not None:
            await self.ahead_audio.wait_metadata()
        if not hasattr(voice, "sample_rate"):
            await speech_ahead.initialize_voice(voice, run_in_executor)
        if callable(self.player):
            self.player = self.player()
        is_say_all = sayAll.SayAllHandler.isRunning()
        if is_say_all:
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
        startup_controller = rate_processing.PocketStartupBuffer(
            voice.sample_rate,
            startup_target_ms,
            adaptive=rate_processing.pocket_uses_adaptive_startup(
                self.task.text,
                engine,
                is_say_all=is_say_all,
            ),
        )
        startup_audio = bytearray()
        playback_started = startup_target_ms == 0
        first_feed_at = None
        started_at = perf_counter()
        fed_bytes = 0

        async def feed_processed(processed):
            nonlocal playback_started, first_feed_at, fed_bytes
            if not processed:
                return
            if not playback_started:
                startup_audio.extend(processed)
                if not startup_controller.should_start(
                    len(startup_audio),
                    perf_counter() * 1000.0,
                ):
                    return
                processed = bytes(startup_audio)
                startup_audio.clear()
                playback_started = True
            if first_feed_at is None:
                first_feed_at = perf_counter()
            fed_bytes += len(processed)
            await run_in_executor(feed_func, processed)

        retain_models = grpc_client._model_retention_values()[0]
        following_voice = (self.next_speech.task.speech_options.voice
                           if self.next_speech is not None else None)
        # Preparing the SAME model needs no retained-model slot. Only use text
        # already submitted in this batch; never borrow NVDA's pending queue.
        allow_ahead = (following_voice is not None
                       and following_voice.properties.get("engine") != "espeak"
                       and (getattr(following_voice, "key", None) == voice.key or retain_models))
        if self.ahead_audio is not None:
            speech_stream = self.ahead_audio.stream()
        elif allow_ahead or speech_ahead.busy():
            speech_stream = speech_ahead.serialized_stream(self.task, run_in_executor)
        else:
            speech_stream = await self.task.generate_audio()
        feed_func = self.player.feed
        producer = None
        if allow_ahead or (self.next_voice is not None and retain_models):
            # Native WavePlayer.feed applies backpressure. Waiting until its last
            # feed returns misses the playback window. Drain already-generated
            # request PCM independently, then hint only after audio_end. This
            # transfers existing stream bytes, not new synthesis or a page scan.
            import asyncio
            pending = asyncio.Queue()
            hint_epoch = grpc_client.preparation_epoch()

            async def collect_generated_audio():
                generated_bytes = 0
                try:
                    async for samples in speech_stream:
                        generated_bytes += len(samples)
                        pending.put_nowait((True, samples))
                    buffered_seconds = generated_bytes / (2 * voice.sample_rate * plan.sonic_speed) - (perf_counter() - first_feed_at if first_feed_at else 0)
                    if buffered_seconds >= .5:
                        try:
                            if allow_ahead:
                                # AheadAudio owns at most this one successor;
                                # it does not recursively prepare a third task.
                                started = self.next_speech.start_ahead(hint_epoch)
                                if not started and self.next_voice is not None and retain_models:
                                    await run_in_executor(self.next_voice.prepare, hint_epoch)
                            elif self.next_voice is not None:
                                await run_in_executor(self.next_voice.prepare, hint_epoch)
                        except Exception:
                            log.debugWarning("Sonata reserve-model preparation was skipped", exc_info=True)
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    pending.put_nowait((False, error))
                finally:
                    await speech_stream.aclose()
                    pending.put_nowait(None)

            producer = asyncio.create_task(collect_generated_audio())

            async def generated_audio():
                while True:
                    item = await pending.get()
                    if item is None:
                        return
                    ok, value = item
                    if not ok:
                        raise value
                    yield value

            output_stream = generated_audio()
        else:
            output_stream = speech_stream
        completed = False
        try:
            async for wave_samples in output_stream:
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
            if allow_ahead or self.ahead_audio is not None:
                await run_in_executor(self.player.sync)
            else:
                self.player.sync()
        finally:
            if producer is not None:
                producer.cancel()
                with suppress(asyncio.CancelledError):
                    await producer
            first_feed_ms = (
                -1
                if first_feed_at is None
                else int((first_feed_at - started_at) * 1000)
            )
            log.debug(
                "Sonata final audio timing: %s startupBufferTargetMs=%d "
                "startupBufferEffectiveMs=%d startupBufferAdaptive=%s firstFeedMs=%d",
                processor.diagnostic(completed),
                startup_target_ms,
                int(startup_controller.effective_target_ms),
                startup_controller.adaptive,
                first_feed_ms,
            )


def _partition_rejected_graphemes(text, codepoints):
    """Partition only rejected original units, without joining across them."""
    if not isinstance(text, str) or len(text) > _spokenWords.MAX_TEXT:
        return None
    try:
        rejected = set(codepoints)
    except TypeError:
        return None
    if not rejected or len(rejected) > 512 or not rejected.issubset({ord(ch) for ch in text}):
        return None
    parts = []
    for unit in grapheme_clusters(text):
        blocked = any(ord(ch) in rejected for ch in unit)
        if parts and parts[-1][0] == blocked:
            parts[-1] = blocked, parts[-1][1] + unit
        else:
            parts.append((blocked, unit))
        if len(parts) > 256:
            return None
    return parts if any(not blocked and part.strip() for blocked, part in parts) else None


class ConfiguredInputRecoveryTask:
    """Recover at playback turn without changing the user's selected voice."""
    def __init__(self, primary, original_text, language, character_mode=False, *, player_for_voice=None):
        self.primary = primary
        self.original_text = original_text
        self.language = language
        self.character_mode = character_mode
        self.player_for_voice = player_for_voice

    async def __call__(self):
        try:
            await self.primary()
        except grpc_client.TextBoundaryRequestError as error:
            # Native chunk admission occurs before its first PCM. Never replay
            # a request if an engine has nevertheless already emitted audio.
            if getattr(error, "partial_audio", False):
                if self.primary.player is not None:
                    await run_in_executor(self.primary.player.sync)
                raise
            if not callable(self.player_for_voice) or not EspeakFallbackVoice.is_available():
                raise
            provider = copy(self.primary.task)
            provider.speech_options = provider.speech_options.copy()
            fallback = EspeakFallbackVoice(self.language, provider.speech_options.voice)
            provider.speech_options.set_voice(fallback)
            # Keep the already prepared words, parameters and indexes. Resolve
            # the registered fallback-rate player only at this playback turn.
            await SpeechTask(provider, lambda: self.player_for_voice(fallback))()
        except grpc_client.UnsupportedSileroInputError as error:
            if getattr(error, "partial_audio", False):
                if self.primary.player is not None:
                    await run_in_executor(self.primary.player.sync)
                raise
            if self.character_mode:
                raise
            parts = _partition_rejected_graphemes(
                self.original_text, getattr(error, "unsupported_codepoints", ()),
            )
            prepared_parts = _partition_rejected_graphemes(
                self.primary.task.text, getattr(error, "unsupported_codepoints", ()),
            )
            if parts is None or prepared_parts is None or len(parts) != len(prepared_parts):
                raise
            for (blocked, original), (prepared_blocked, prepared) in zip(parts, prepared_parts):
                if blocked != prepared_blocked:
                    raise
                expected = original if blocked else _spokenWords.basic(original, self.language)
                if " ".join(expected.split()) != " ".join(prepared.split()):
                    # Do not reinterpret a split numeric identifier, map through
                    # a transliteration guess, or drop newly expanded letters.
                    raise
            reported = False
            for blocked, text in prepared_parts:
                if blocked:
                    if not reported:
                        if self.primary.player is not None:
                            await run_in_executor(self.primary.player.sync)
                        _report_unsupported_silero_segment(error)
                        reported = True
                    continue
                if not text.strip():
                    continue
                provider = copy(self.primary.task)
                provider.text = text
                try:
                    await SpeechTask(provider, self.primary.player)()
                except (grpc_client.SileroRequestError, grpc_client.HelperDisconnectedError) as segment_error:
                    if getattr(segment_error, "partial_audio", False) and self.primary.player is not None:
                        await run_in_executor(self.primary.player.sync)
                    _report_unsupported_silero_segment(segment_error)


class BreakTask:
    __slots__ = [
        "task",
        "player",
    ]

    def __init__(self, task, player):
        self.task = task
        self.player = player

    async def __call__(self):
        if callable(self.player):
            self.player = self.player()
        if callable(self.task):
            self.task = self.task()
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


def _report_unsupported_silero_segment(error):
    if grpc_client.shutdown_requested():
        return
    # Do not synthesize the warning through the same rejecting voice. Keep an
    # accessible braille notification, audible cue and visible warning log,
    # without opening a dialog or moving focus. Never log the user's full text.
    message = (_("Sonata's speech helper stopped. Later segments will restore the selected voice and continue.")
               if isinstance(error, grpc_client.HelperDisconnectedError) else
               _("Sonata has no verified spoken name for this character. Later speech continues; details are in the NVDA log.")
               if isinstance(error, grpc_client.UnsupportedCharacterInputError) else
               _("Sonata could not complete its fallback speech. Later segments continue; details are in the NVDA log.")
               if isinstance(error, grpc_client.EspeakRequestError) else
               _("Sonata skipped an unsupported Silero speech segment. Later segments continue; details are in the NVDA log.")
               if isinstance(error, grpc_client.UnsupportedSileroInputError) else
               _("Sonata could not complete a Silero speech segment. Later segments continue; details are in the NVDA log."))
    log.warning("%s %s", message, error)
    def notify():
        if grpc_client.shutdown_requested():
            return
        import braille
        import tones
        try:
            braille.handler.message(message)
        except Exception:
            log.exception("Could not display the unsupported Silero input braille notification")
        finally:
            tones.beep(440, 80)
    try:
        import queueHandler
        queueHandler.queueFunction(queueHandler.eventQueue, notify)
    except Exception:
        log.exception("Could not queue the unsupported Silero input notification")


def _speech_text_segments(text_list, engine):
    # An NVDA string is one semantic speech segment. Keep its own atomic
    # preflight for Silero; preserve batching for every other engine.
    return list(text_list) if engine == "silero" else ["\n".join(text_list)]


async def _reject_unsupported_spelling(codepoints):
    raise grpc_client.UnsupportedCharacterInputError("Verified character words unavailable: " + codepoints)


async def _process_speech_sequence(speech_seq):
    # Inspect only NVDA's already submitted speech, never the page/document.
    following = upcoming = following_task = None
    for item in reversed(speech_seq):
        primary = getattr(item, "primary", item)
        if not hasattr(primary, "next_voice"):
            continue
        # NVDA can tag an inter-span space with the document's base language.
        # It must not hide the next genuinely spoken model from lookahead.
        if not primary.task.text.strip():
            continue
        voice = primary.task.speech_options.voice
        # Same-voice successors were formerly skipped here. Keep their source
        # boundaries/options intact and link the immediate spoken task only.
        if hasattr(primary, "next_speech"):
            primary.next_speech = following_task
        if following is not None and getattr(following, "key", None) != getattr(voice, "key", None):
            upcoming = following
        if upcoming is not None and getattr(upcoming, "prepare", None) is not None:
            primary.next_voice = upcoming
        following = voice
        following_task = primary
    try:
        for callable in speech_seq:
            if grpc_client.shutdown_requested():
                break
            try:
                await callable()
            except grpc_client.HelperShuttingDownError:
                break
            except (grpc_client.SpeechRequestError, grpc_client.HelperDisconnectedError) as error:
                if grpc_client.shutdown_requested():
                    break
                _report_unsupported_silero_segment(error)
                continue
            except Exception as e:
                if grpc_client.shutdown_requested():
                    break
                if isinstance(e, CancelledError):
                    log.debug("Canceld speech task {callable}", exc_info=True)
                else:
                    log.exception(f"Failed to execute speech task {callable}", exc_info=True)
                break
    finally:
        for item in speech_seq:
            primary = getattr(item, "primary", item)
            cleanup = getattr(primary, "close_ahead", None)
            if cleanup is not None:
                await cleanup()


@asyncio_coroutine_to_concurrent_future
async def prepare_voice(voice, hint_epoch):
    return await run_in_executor(voice.prepare, hint_epoch)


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
        text_processing.TextContextCommandV1,
        CharacterModeCommand,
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
        legacy_voice = None
        try:
            if saved_driver_config is None:
                raise KeyError
            voice_key = saved_driver_config["voice"]
            legacy_voice = legacy_inflect_voice(self.voices, voice_key)
            configured_voice = legacy_voice or next(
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
        saved_variant = saved_variant_id(configured_voice.family_key,
            legacy_voice.variant_key if legacy_voice is not None else family_config.get("variant"))
        if not any(voice.variant_key == saved_variant for voice in family_voices):
            saved_variant = (
                saved_driver_config.get("variant")
                if saved_driver_config is not None
                else None
            )
        saved_variant = saved_variant_id(configured_voice.family_key, saved_variant)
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
        api = getattr(self, "_speechTextProcessingApi", None)
        if api is not None:
            api.close()
        self.cancel()
        self.tts.shutdown()
        for player in self._players.values():
            player.close()
        self._players.clear()

    def getSpeechTextProcessingApi(self, protocol_version: int = 1) -> text_processing.TextProcessingApiV1 | None:
        """Opt-in discovery; old callers keep the unchanged model safety path."""
        if type(protocol_version) is not int or protocol_version != text_processing.PROTOCOL_VERSION:
            return None
        api = getattr(self, "_speechTextProcessingApi", None)
        if api is None:
            api = self._speechTextProcessingApi = text_processing.TextProcessingApiV1(self)
        return None if api._closed else api

    def speak(self, speechSequence):
        api = getattr(self, "_speechTextProcessingApi", None)
        if api is not None:
            # Preparation ran before NVDA dictionaries. Consume once, but never
            # bypass basic/model safety or alter routing/batching from metadata.
            api.consume_dispatch(speechSequence)
            # Direct callers may supply a single-pass iterable. Materialize it
            # only after bound-list identity has been checked, before scanning
            # for markers; do not exhaust it ahead of normal speech preparation.
            if not isinstance(speechSequence, (list, tuple)):
                speechSequence = list(speechSequence)
            if any(type(item) is text_processing.TextContextCommandV1 for item in speechSequence):
                # A direct synth caller may not traverse pre_synthSpeak. Treat
                # unbound metadata as legacy text, not a synthesis boundary.
                speechSequence = [item for item in speechSequence
                                  if type(item) is not text_processing.TextContextCommandV1]
        with self.tts.create_synthesis_context():
            self._fast_prepare_and_run_speech_task(speechSequence)

    def _fast_prepare_and_run_speech_task(self, speechSequence):
        # Starting ordinary speech is not a user navigation/cancel signal; an
        # explicit structural lookahead hint may have just preceded this call.
        self.cancel(_invalidate_preparation=False)
        speech_seq = []
        text_list = []
        original_text_list = []
        character_mode_list = []
        index_command_list = []
        pocket_low_latency = False
        base_voice = self.tts.speech_options.voice
        active_voice = base_voice
        character_mode = False
        latin_fallback = None
        interface_language = languageHandler.getLanguage()
        interface_fallbacks = {}

        def interface_fallback(language, source_voice):
            if language not in interface_fallbacks:
                interface_fallbacks[language] = (
                    EspeakFallbackVoice(language, source_voice)
                    if EspeakFallbackVoice.is_available() and EspeakFallbackVoice.supports_language(language)
                    else None
                )
            return interface_fallbacks[language]

        speechSequence = text_sanitization.repair_bidi_language_switching(
            speechSequence,
            LangChangeCommand,
        )

        def flush_text():
            if not text_list:
                return
            for text_index, text in enumerate(_speech_text_segments(text_list, active_voice.properties.get("engine", "vits"))):
                task = SpeechTask(
                    self.tts.create_speech_provider(text, voice=active_voice,
                        pocket_low_latency=pocket_low_latency,
                        **({'character_mode':True} if fixed_letter_clips.request_token(
                            text,getattr(active_voice,'metadata',{}),character_mode=character_mode_list[text_index]) else {})),
                    lambda voice=active_voice: self._get_player_for_voice(voice))
                task = ConfiguredInputRecoveryTask(
                    task, original_text_list[text_index], active_voice.language,
                    character_mode_list[text_index],
                    player_for_voice=self._get_player_for_voice,
                )
                speech_seq.append(task)
            # Keep the original model text/request intact. We cannot locate
            # an interior marker within its PCM without splitting synthesis;
            # report those markers at this existing playback boundary instead
            # of delaying them through every later language/model in the batch.
            if index_command_list:
                speech_seq.append(IndexReachedTask(self._on_index_reached, list(index_command_list)))
                index_command_list.clear()
            text_list.clear()
            original_text_list.clear()
            character_mode_list.clear()

        for item in speechSequence:
            item_type = type(item)
            if getattr(item, "sonataPocketLowLatency", False):
                flush_text()
                pocket_low_latency = True
                continue
            if item_type is IndexCommand:
                if text_list:
                    index_command_list.append(item.index)
                else:
                    # Say All's lineReached marker precedes its text. It must
                    # not wait for that entire paragraph to finish. This task
                    # runs at playback turn, never during speculative synthesis.
                    speech_seq.append(IndexReachedTask(self._on_index_reached, [item.index]))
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
            elif item_type is CharacterModeCommand:
                flush_text()
                character_mode = item.state
                continue
            elif item_type is str:
                original_voice = active_voice
                for segment_voice, segment in script_routing.input_segments(
                        item, original_voice, base_voice, getattr(self, "voices", ()),
                        character_mode=character_mode,interface_language=interface_language,
                        fallback_voice_factory=interface_fallback):
                    if segment_voice is None:
                        if latin_fallback is None:
                            latin_fallback = EspeakFallbackVoice("en", original_voice)
                        segment_voice = latin_fallback
                    if segment_voice is not active_voice:
                        flush_text()
                        active_voice = segment_voice
                    expanded = segment
                    metadata=getattr(active_voice,'metadata',{})
                    fixed_request = (fixed_letter_clips.request_token(segment,metadata,character_mode=character_mode)
                                     or fixed_digit_clips.request_token(segment,metadata))
                    if fixed_request is not None:
                        # Keep original numeric identity before spelling and
                        # batching can turn it into words or adjoining prose.
                        flush_text()
                    elif character_mode:
                        packet = _spokenWords.character_packet(segment, active_voice.language)
                        if any(words is None for _, words, _ in packet):
                            flush_text()
                            for raw, words, kind in packet:
                                if words is None:
                                    codes = ", ".join("U+%04X" % ord(ch) for ch in raw)
                                    speech_seq.append(lambda value=codes: _reject_unsupported_spelling(value))
                                else:
                                    spoken = _spokenWords.spell(raw, active_voice.language) if kind == 'sourced_name' else words
                                    task = SpeechTask(self.tts.create_speech_provider(spoken, voice=active_voice),
                                                      lambda voice=active_voice: self._get_player_for_voice(voice))
                                    speech_seq.append(task)
                            continue
                        expanded = _spokenWords.join_character_packet(packet, active_voice.language)
                    else:
                        words = _spokenWords.isolated_character_words(segment, active_voice.language)
                        if words is not None:
                            expanded = words
                    text_list.append(expanded)
                    original_text_list.append(segment)
                    character_mode_list.append(character_mode)
                    if fixed_request is not None:
                        flush_text()
                if active_voice is not original_voice:
                    flush_text()
                    active_voice = original_voice
                continue
            flush_text()
            if item_type is BreakCommand:
                player = lambda voice=active_voice: self._get_player_for_voice(voice)
                speech_seq.append(
                    BreakTask(
                        lambda voice=active_voice, ms=item.time: self.tts.create_break_provider(ms, voice=voice),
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
        speech_seq.append(
            DoneSpeakingTask(
                lambda voice=active_voice: self._get_player_for_voice(voice),
                self._on_index_reached,
            )
        )
        self._current_task = process_speech(
            speech_seq
        ).result()

    def cancel(self, _invalidate_preparation=True):
        api = getattr(self, "_speechTextProcessingApi", None)
        if api is not None:
            api.clear_dispatch()
        if _invalidate_preparation:
            grpc_client.invalidate_preparation()
        if self._current_task is not None:
            asyncio_cancel_task(self._current_task)
        for player in self._players.values():
            player.stop()

    def prepare_language(self, language):
        """Optional structural-language hint from First or another caller.

        No settings change, page query, download or speech. Existing retention
        opt-in and reserve count apply. A hint never selects the target voice.
        """
        base = self.tts.speech_options.voice
        voice = select_voice_for_language(self.voices, base, language)
        if voice is None or not callable(getattr(voice, "prepare", None)):
            return None
        return prepare_voice(voice, grpc_client.preparation_epoch())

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
        legacy_voice = legacy_inflect_voice(self.voices, value)
        if legacy_voice is not None:
            old_value = legacy_voice.key
            value = legacy_voice.family_key
        elif value in self._voice_map:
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
        value = saved_variant_id(self.__voice, value)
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
        saved_speaker = saved_variant_speaker(SonataConfig, target, family_config)
        if saved_speaker in target.speaker_names:
            self.tts.speaker = saved_speaker
        elif previous_speaker in target.speaker_names:
            self.tts.speaker = previous_speaker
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
            if (representative.properties.get("engine") != "supertonic"
                    and getattr(representative,'metadata',{}).get('pocket_family')!='africa' and languages):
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
        # SpeechOptions snapshots the name independently of SonataVoice's
        # numeric helper ID. Keep both aligned after rename/removal; otherwise
        # the ring and new queued utterances still advertise the old bank.
        self.tts.speaker = voice.speaker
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
