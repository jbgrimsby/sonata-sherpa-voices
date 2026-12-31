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
from . import neural_fallback
from . import danish_letter_names
from . import fixed_digit_clips
from . import fixed_letter_clips
from . import text_processing
from . import speech_request_api
from . import faroese_mms_digits
from ._config import SonataConfig
from .helpers import update_displaied_params_on_voice_change
from .language_switching import select_default_voice_for_family, select_voice_for_language
from .voice_grouping import legacy_inflect_voice, saved_variant_id, saved_variant_speaker, speaker_display_name, SERBSKI_ID
from . import silero_selection
from . import amharic_character_readings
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
    DanishLetterNameVoice,
    SpeakerNotFoundError,
    SpeechOptions,
)
# tts_system adds the add-on's libs directory during a fresh NVDA startup.
import sonata_kokoro_japanese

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
        # An owned native path captures its generation before scheduling or
        # model output. Legacy players retain the exact existing feed method.
        make_owned_feed=getattr(self.player,'createOwnedFeed',None)
        feed_func=make_owned_feed() if callable(make_owned_feed) else self.player.feed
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
        if engine == 'pocket_native' and not callable(make_owned_feed):
            import asyncio
            # Cancellation of an asyncio task cannot recall an executor call
            # already queued before the first WavePlayer.feed. Check its owned
            # stop witness at execution,not merely before scheduling that call.
            owner = asyncio.current_task()
            native_feed = feed_func
            def feed_func(data):
                if not getattr(owner, '_sonataStopRequested', False):
                    return native_feed(data)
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
            else:
                # Cancellation can arrive while the player is applying
                # backpressure, with the async generator suspended at yield.
                # Ending this task alone does not close that owned stream.
                close = getattr(output_stream, "aclose", None)
                if close is not None:
                    await close()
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
    def __init__(self, primary, original_text, language, character_mode=False, *, player_for_voice=None,
                 protected_fragment=False, symbol_language=None, voices=(), interface_language=None):
        self.primary = primary
        self.original_text = original_text
        self.language = language
        self.character_mode = character_mode
        self.player_for_voice = player_for_voice
        self.protected_fragment = protected_fragment
        self.symbol_language = language if symbol_language is None else symbol_language
        self.voices = tuple(voices)
        self.interface_language = interface_language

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
            if not callable(self.player_for_voice):
                raise
            source = self.primary.task.speech_options.voice
            # Do not reinterpret explicit spelling or dictionary replacement
            # language. Only ordinary,already-prepared compatible speech may
            # try the configured interface language after its own language.
            recovery_text = (None if self.character_mode or self.protected_fragment
                             else self.primary.task.text)
            for candidate in neural_fallback.recovery_candidates(
                    self.voices, source, self.language, self.interface_language, recovery_text):
                fallback = neural_fallback.bind(candidate, source)
                provider = copy(self.primary.task)
                provider.speech_options = provider.speech_options.copy()
                provider.speech_options.voice = fallback
                # Never send another model's speaker name/bank to this voice.
                provider.speech_options._speaker = None
                try:
                    log.debug("Sonata request recovery: installed neural %s -> %s; language=%s",
                              source.key, fallback.key, self.language)
                    attempt = SpeechTask(provider, lambda voice=fallback: self.player_for_voice(voice))
                    await attempt()
                    return
                except grpc_client.TextBoundaryRequestError as refused:
                    if getattr(refused, "partial_audio", False):
                        if attempt.player is not None and not callable(attempt.player):
                            await run_in_executor(attempt.player.sync)
                        raise
                    # One pass over the finite inventory; no recursive recovery,
                    # dictionary/number rerun or retry of an already tried voice.
                    continue
            if not EspeakFallbackVoice.is_available():
                raise
            provider = copy(self.primary.task)
            provider.speech_options = provider.speech_options.copy()
            fallback = EspeakFallbackVoice(self.language, source)
            provider.speech_options.set_voice(fallback)
            log.debug("Sonata request recovery: no accepting installed neural voice for %s; using eSpeak",
                      self.language)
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
            preparation_language = _spokenWords.numeric_context_language(self.symbol_language, self.language)
            preserve_word_marks = (_spokenWords._basic_number_text(self.original_text, preparation_language,
                numbers=not self.protected_fragment) == self.original_text)
            for (blocked, original), (prepared_blocked, prepared) in zip(parts, prepared_parts):
                if blocked != prepared_blocked:
                    raise
                expected = original if blocked else _spokenWords.basic(original,
                    preparation_language,
                    symbol_language=self.symbol_language,
                    preserve_word_marks=preserve_word_marks,
                    **({'numbers':False} if self.protected_fragment else {}))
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

def create_wave_player(sample_rate, *, owned=False):
    # Import/load the separate native component only for a qualified model.
    # Never replace nvwave.WavePlayer or NVDA's installed helper DLL.
    if owned:
        from ._owned_audio import WavePlayer as player_class
    else:
        player_class = WavePlayer
    return player_class(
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
               _("The selected Phonon speaker is unavailable. No other speaker was substituted. Select Default voice or restore the bank.")
               if isinstance(error, grpc_client.PhononBankRequestError) else
               _("Sonata could not complete a Linnet speech segment. Later segments continue; details are in the NVDA log.")
               if isinstance(error, grpc_client.LinnetRequestError) else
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
        speech_request_api.ReviewContextCommand,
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
    # Shared dictionary provenance is independent of a model's audio backend.
    dictionary_context_protocol = 1

    # Optional private NVDA source proposal,not an installed/global hook.
    # Released versions have no such command and take the unchanged path.
    try:
        from speech.commands import DictionaryOverrideCommand as dictionary_context_command
    except ImportError:
        dictionary_context_command = None
    else:
        supportedCommands.add(dictionary_context_command)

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
        parameter_owner_resolved = False
        try:
            if saved_driver_config is None:
                raise KeyError
            voice_key = saved_driver_config["voice"]
            from . import selector_policy
            legacy_voice = (selector_policy.legacy_voice(self.voices,voice_key,saved_driver_config.get('variant')) or silero_selection.legacy_voice(self.voices, voice_key,
                saved_driver_config.get('variant')) or legacy_inflect_voice(self.voices, voice_key))
            configured_voice = legacy_voice or next(
                filter(
                    lambda voice: (
                        (voice.key == voice_key if silero_selection.is_silero(voice) else voice.key.startswith(voice_key))
                        or voice.family_key == voice_key
                    ),
                    self.voices,
                )
            )
            if silero_selection.is_silero(configured_voice) and voice_key == configured_voice.family_key:
                legacy_voice = None
            parameter_owner_resolved = True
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
        configured_voice = legacy_voice if legacy_voice is not None and legacy_voice.variant_key==saved_variant else select_default_voice_for_family(
            family_voices,
            saved_variant,
            languageHandler.getLanguage(),
        )
        init_speech_options = SpeechOptions(voice=configured_voice)
        self.tts = SonataTextToSpeechSystem(
            self.voices, speech_options=init_speech_options
        )
        self._stock_compat = None
        self.supportedCommands = set(type(self).supportedCommands)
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
        try:
            self._sync_stock_compat()
            if parameter_owner_resolved:
                self._bind_pocket_parameters()
        except Exception:
            self.terminate()
            raise

    def terminate(self):
        self.__dict__.pop('_model_update_speech', None)
        bridge = getattr(self, '_stock_compat', None)
        if bridge is not None:
            bridge.close()
            self._stock_compat = None
        shared_api = getattr(self, "_sharedSpeechRequestApi", None)
        if shared_api is not None:
            shared_api.close()
        api = getattr(self, "_speechTextProcessingApi", None)
        if api is not None:
            api.close()
        self.cancel()
        self.tts.shutdown()
        for player in self._players.values():
            player.close()
        self._players.clear()

    def _sync_stock_compat(self):
        bridge = getattr(self, '_stock_compat', None)
        if (bridge is None and self.dictionary_context_protocol == 1
                and type(self).dictionary_context_command is None):
            import importlib
            import speechDictHandler
            from .stock_dictionary_compat import Bridge
            bridge = Bridge(self, importlib.import_module('speech.speech'), speechDictHandler)
            self._stock_compat = bridge
            self.dictionary_context_command = bridge.command
            self.supportedCommands.add(bridge.command)

    def getSpeechTextProcessingApi(self, protocol_version: int = 1) -> text_processing.TextProcessingApiV1 | None:
        """Opt-in discovery; old callers keep the unchanged model safety path."""
        if type(protocol_version) is not int or protocol_version != text_processing.PROTOCOL_VERSION:
            return None
        api = getattr(self, "_speechTextProcessingApi", None)
        if api is None:
            api = self._speechTextProcessingApi = text_processing.TextProcessingApiV1(self)
        return None if api._closed else api

    def getSharedSpeechRequestApi(self, protocol_version: int = 1):
        """Explicit original-review contract;no producer/default activation."""
        if type(protocol_version) is not int or protocol_version != speech_request_api.PROTOCOL_VERSION:
            return None
        api = getattr(self, "_sharedSpeechRequestApi", None)
        if api is None:
            api = self._sharedSpeechRequestApi = speech_request_api.SharedSpeechRequestApi(self)
        return None if api._closed else api

    def speak(self, speechSequence):
        if (getattr(self, '_model_update_speech', None) is not None
                and not getattr(self, '_model_update_planning', False)):
            from . import temporary_model
            with temporary_model.synthesis_context(self, grpc_client):
                self._model_update_planning = True
                try:
                    return self.speak(speechSequence)
                finally:
                    self._model_update_planning = False
        native_dictionary_dispatch=()
        dictionary_command=getattr(self,'dictionary_context_command',None)
        native_review_dispatch = ()
        shared_api = getattr(self, "_sharedSpeechRequestApi", None)
        if shared_api is not None:
            native_review_dispatch = shared_api.consume_dispatch(speechSequence)
            if not isinstance(speechSequence, (list, tuple)):
                speechSequence = list(speechSequence)
            speechSequence = [item for item in speechSequence
                              if type(item) is not speech_request_api.ReviewContextCommand]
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
        # Native/add-on text carriers are still strings. Copy only their
        # underlying value AFTER context validation; attributes grant no trust.
        speechSequence = [str.__str__(item) if isinstance(item, str) else item for item in speechSequence]
        if dictionary_command is not None:
            from . import native_dictionary_context
            voice=self.tts.speech_options.voice
            native_review_dispatch=native_dictionary_context.reindex(
                speechSequence,dictionary_command,native_review_dispatch)
            speechSequence,native_dictionary_dispatch=native_dictionary_context.bind(
                speechSequence,dictionary_command,getattr(voice,'metadata',{}),voice.language)
        with self.tts.create_synthesis_context():
            selected_voice = self.tts.speech_options.voice
            scoped_review = native_review_dispatch if faroese_mms_digits.selected(
                getattr(selected_voice,'metadata',{}),selected_voice.language) else ()
            self._fast_prepare_and_run_speech_task(speechSequence,
                **({'native_review_dispatch':scoped_review} if scoped_review else {}),
                **({'native_dictionary_dispatch':native_dictionary_dispatch} if native_dictionary_dispatch else {}))

    def canUseModelUpdateSpeech(self, root):
        from . import temporary_model
        try:
            return bool(temporary_model.eligible(self, root))
        except (OSError, ValueError):
            return False

    def beginModelUpdateSpeech(self, root, token):
        from . import temporary_model
        return temporary_model.activate(self, root, token, grpc_client)

    def endModelUpdateSpeech(self, token):
        from . import temporary_model
        return temporary_model.deactivate(self, token)

    def _fast_prepare_and_run_speech_task(self, speechSequence, *, native_review_dispatch=(),native_dictionary_dispatch=()):
        # Starting ordinary speech is not a user navigation/cancel signal; an
        # explicit structural lookahead hint may have just preceded this call.
        self.cancel(_invalidate_preparation=False)
        speech_seq = []
        text_list = []
        original_text_list = []
        character_mode_list = []
        index_command_list = []
        silero_indexes_after_text = {}
        pocket_low_latency = False
        base_voice = self.tts.speech_options.voice
        faroese_digit_route = faroese_mms_digits.selected(getattr(base_voice,'metadata',{}),base_voice.language)
        active_voice = base_voice
        character_mode = False
        protected_fragment = False
        declared_number_language = None
        latin_fallback = None
        interface_language = languageHandler.getLanguage()
        interface_fallbacks = {}

        def interface_fallback(language, source_voice):
            key=(language,neural_fallback.identity(source_voice))
            if key not in interface_fallbacks:
                installed=neural_fallback.candidates(getattr(self,'voices',()),source_voice,language)
                interface_fallbacks[key] = (neural_fallback.bind(installed[0],source_voice) if installed else
                    EspeakFallbackVoice(language, source_voice)
                    if EspeakFallbackVoice.is_available() and EspeakFallbackVoice.supports_language(language)
                    else None
                )
            return interface_fallbacks[key]

        def danish_fallback(language,source_voice):
            installed=neural_fallback.candidates(getattr(self,'voices',()),source_voice,language)
            return neural_fallback.bind(installed[0],source_voice)if installed else DanishLetterNameVoice(language,source_voice)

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
                        **({'number_language':declared_number_language} if declared_number_language
                           and _spokenWords.locale_code(active_voice.language)==_spokenWords.locale_code(declared_number_language) else {}),
                        **({'protected_fragment':True} if protected_fragment else {}),
                        **({'character_mode':True} if
                           (character_mode_list[text_index] and _spokenWords.locale_code(active_voice.language) in ('ha','sa'))
                           or (character_mode_list[text_index] and getattr(active_voice,'metadata',{}).get('catalog_id')
                               == 'kokoro-multi-lang-v1_0-ja')
                           or (character_mode_list[text_index] and _spokenWords.locale_code(active_voice.language) == 'am'
                               and amharic_character_readings.selected(getattr(active_voice,'metadata',{}), active_voice.language))
                           or fixed_letter_clips.request_token(
                            text,getattr(active_voice,'metadata',{}),character_mode=character_mode_list[text_index]) else {})),
                    lambda voice=active_voice: self._get_player_for_voice(voice))
                task = ConfiguredInputRecoveryTask(
                    task, original_text_list[text_index],
                    (declared_number_language if declared_number_language
                     and _spokenWords.locale_code(active_voice.language)==_spokenWords.locale_code(declared_number_language)
                     and getattr(active_voice,'metadata',{}).get('pocket_family')!='africa'
                     else active_voice.language),
                    character_mode_list[text_index],
                    symbol_language=active_voice.language,
                    player_for_voice=self._get_player_for_voice,
                    voices=getattr(self,'voices',()),
                    interface_language=interface_language,
                    **({'protected_fragment':True} if protected_fragment else {}),
                )
                speech_seq.append(task)
                # Silero already plays each string as an independent task.
                # Its markers can run at those boundaries without any new
                # synthesis split or change to the current voice/options.
                indexes = silero_indexes_after_text.pop(text_index + 1, None)
                if indexes:
                    speech_seq.append(IndexReachedTask(self._on_index_reached, indexes))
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

        native_review_decisions = dict(native_review_dispatch)
        native_dictionary_positions=frozenset(native_dictionary_dispatch)
        for item_position, item in enumerate(speechSequence):
            item_type = type(item)
            if getattr(item, "sonataPocketLowLatency", False):
                flush_text()
                pocket_low_latency = True
                continue
            if item_type is IndexCommand:
                if text_list:
                    if active_voice.properties.get("engine") == "silero":
                        silero_indexes_after_text.setdefault(len(text_list), []).append(item.index)
                    else:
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
                declared_number_language = requested_language if isinstance(requested_language, str) else None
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
                    if (espeak_voice.is_available()
                            and espeak_voice.supports_language(requested_language)):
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
                            "a usable NVDA eSpeak voice for %s; using selected voice %s",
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
                native_dictionary_label=item_position in native_dictionary_positions
                effective_character_mode=character_mode and not native_dictionary_label
                original_voice = active_voice
                segments = script_routing.input_segments(
                        item, original_voice, base_voice, getattr(self, "voices", ()),
                        character_mode=effective_character_mode,interface_language=interface_language,
                        fallback_voice_factory=interface_fallback,
                        **({'dictionary_literal':True}if native_dictionary_label else {}))
                if (effective_character_mode and item in ('a', 'A', 'b', 'B')
                        and _spokenWords.locale_code(declared_number_language) == 'en'
                        and getattr(original_voice, 'metadata', {}).get('catalog_id') == 'vits-melo-tts-zh_en'):
                    # The bilingual graph can return near-silence for these
                    # single-letter inputs. Let the English spelling path name
                    # them without rewriting matched dictionary output.
                    fallback = EspeakFallbackVoice(declared_number_language, original_voice)
                    if fallback.is_available() and fallback.supports_language(declared_number_language):
                        segments = [(fallback, item)]
                segments = danish_letter_names.spelling_segments(
                    item, original_voice, segments, effective_character_mode, danish_fallback)
                for segment_voice, segment, fragment in script_routing.split_numeric_context(
                        item,segments,character_mode=effective_character_mode):
                    fragment=fragment or native_dictionary_label
                    if segment_voice is None:
                        if latin_fallback is None:
                            latin_fallback = EspeakFallbackVoice("en", original_voice)
                        segment_voice = latin_fallback
                    # This model's finite digit safety repair must not
                    # reinterpret a bound native label/identity/silence. The
                    # existing optional API has already validated this record.
                    observed_native = native_review_decisions.get(item_position)
                    if observed_native is not None and faroese_mms_digits.native_veto(
                            observed_native,getattr(segment_voice,'metadata',{}),segment_voice.language):
                        fragment = True
                    if segment_voice is not active_voice or fragment != protected_fragment:
                        flush_text()
                        active_voice = segment_voice
                        protected_fragment = fragment
                    expanded = segment
                    metadata=getattr(active_voice,'metadata',{})
                    digit_words = (faroese_mms_digits.prepare(segment,active_voice.language,metadata,
                        numbers=not character_mode,digits=character_mode,
                        declared_language=declared_number_language,protected=protected_fragment)
                        if faroese_digit_route and segment == item else None)
                    fixed_request = None if protected_fragment else (fixed_letter_clips.request_token(segment,metadata,character_mode=character_mode)
                                     or fixed_digit_clips.request_token(segment,metadata))
                    if fixed_request is not None:
                        # Keep original numeric identity before spelling and
                        # batching can turn it into words or adjoining prose.
                        flush_text()
                    elif digit_words is not None:
                        # Whole words go ordinary once,not letter-by-letter;
                        # no shared Faroese table/CLDR or surrounding text edit.
                        expanded = digit_words
                    elif (effective_character_mode and not protected_fragment and segment == item
                          and sonata_kokoro_japanese.selected(metadata)
                          and (declared_number_language is None
                               or _spokenWords.locale_code(declared_number_language) == 'ja')
                          and sonata_kokoro_japanese.is_single_kanji(segment)):
                        from characterProcessing import getCharacterDescription
                        name = sonata_kokoro_japanese.character_name(
                            segment, getCharacterDescription)
                        # Without a Japanese name, use this same voice's normal word reader.
                        # Keep the unit separate from adjacent character-mode requests.
                        flush_text()
                        text_list.append(name or segment)
                        original_text_list.append(segment)
                        character_mode_list.append(name is not None)
                        flush_text()
                        continue
                    elif effective_character_mode:
                        packet = _spokenWords.character_packet(segment, active_voice.language,
                            model_metadata=metadata, declared_language=declared_number_language,
                            selected_speaker=(getattr(self.tts.speech_options,'speaker',None)
                                              if active_voice is base_voice else None))
                        if (not protected_fragment and segment == item and active_voice is original_voice
                                and metadata.get('pocket_family') == 'africa'
                                and packet == [(segment, None, 'unresolved')]):
                            from .africa_review_readings import english_review_name
                            language = _spokenWords.locale_code(active_voice.language)
                            # Existing names, including a qualified UI-language
                            # fallback, already won in input_segments.
                            name = (english_review_name(segment, language, metadata)
                                    if not declared_number_language or
                                    _spokenWords.locale_code(declared_number_language) == language else None)
                            if name:
                                fallback = interface_fallback('en', active_voice)
                                if fallback is not None:
                                    flush_text()
                                    speech_seq.append(SpeechTask(
                                        self.tts.create_speech_provider(name, voice=fallback),
                                        lambda voice=fallback: self._get_player_for_voice(voice),
                                    ))
                                    continue
                        if not protected_fragment and any(kind == 'bundled_amharic_model_reading' for _, _, kind in packet):
                            # Approved explicit-spelling components may arrive
                            # coalesced from a word. Keep each finite target as
                            # its own request;never infer original TextInfo scope
                            # or pass arbitrary authored strings as phonemes.
                            flush_text()
                            for raw, words, kind in packet:
                                if words is None:
                                    codes = ', '.join('U+%04X' % ord(ch) for ch in raw)
                                    speech_seq.append(lambda value=codes: _reject_unsupported_spelling(value))
                                else:
                                    spoken = _spokenWords.spell(raw, active_voice.language) if kind == 'sourced_name' else words
                                    task = SpeechTask(self.tts.create_speech_provider(spoken, voice=active_voice,
                                        **({'character_mode': True} if kind == 'bundled_amharic_model_reading' else {})),
                                        lambda voice=active_voice: self._get_player_for_voice(voice))
                                    speech_seq.append(task)
                            continue
                        if any(words is None for _, words, _ in packet):
                            flush_text()
                            for raw, words, kind in packet:
                                if words is None:
                                    codes = ", ".join("U+%04X" % ord(ch) for ch in raw)
                                    speech_seq.append(lambda value=codes: _reject_unsupported_spelling(value))
                                else:
                                    spoken = _spokenWords.spell(raw, active_voice.language) if kind == 'sourced_name' else words
                                    task = SpeechTask(self.tts.create_speech_provider(spoken, voice=active_voice,
                                        **({'character_mode':True} if _spokenWords.locale_code(active_voice.language) in ('ha','sa') else {})),
                                                      lambda voice=active_voice: self._get_player_for_voice(voice))
                                    speech_seq.append(task)
                            continue
                        expanded = _spokenWords.join_character_packet(packet, active_voice.language)
                    elif not protected_fragment:
                        words = _spokenWords.isolated_character_words(segment, active_voice.language)
                        if words is not None:
                            expanded = words
                    text_list.append(expanded)
                    original_text_list.append(segment)
                    character_mode_list.append(effective_character_mode)
                    if fixed_request is not None:
                        flush_text()
                if active_voice is not original_voice:
                    flush_text()
                    active_voice = original_voice
                    protected_fragment = False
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
        shared_api = getattr(self, "_sharedSpeechRequestApi", None)
        if shared_api is not None and _invalidate_preparation:
            shared_api.cancel()
        api = getattr(self, "_speechTextProcessingApi", None)
        if api is not None:
            api.clear_dispatch()
        if _invalidate_preparation:
            grpc_client.invalidate_preparation()
        if self._current_task is not None:
            self._current_task._sonataStopRequested = True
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

    def _get_or_create_player(self, sample_rate, voice=None):
        from . import vekol_text, tuga_profile
        from .apptor_g2p_input import uses_owned_playback as apptor_owned
        from ._spokenWords.burmese_htet_marks import selected as htet_selected
        from sonata_mesm_tts import level as mesm_level
        voice = voice or self.tts.speech_options.voice
        metadata = getattr(voice, 'metadata', {})
        # Every successfully loaded helper voice emits the same mono PCM16
        # protocol through SpeechTask. All these legacy feeds share the entered-
        # callback race,regardless of synthesis backend. A discovery-only object
        # has no remote handle/sample rate and must not activate native playback.
        loaded_pcm = (bool(getattr(voice, 'remote_id', None))
                      and getattr(voice, 'sample_rate', None) == sample_rate)
        fallback_pcm = (getattr(voice, 'properties', {}).get('engine') == 'espeak'
                        and getattr(voice, 'sample_rate', None) == sample_rate)
        owned = (loaded_pcm or fallback_pcm
                 or vekol_text.selected(metadata, voice.language)
                 or bool(tuga_profile.bank(metadata))
                 or htet_selected(metadata, voice.language)
                 # Mesm's queued executor feeds must carry a native Stop
                 # generation, not reopen the ordinary player after cancel.
                 # level() validates the exact published graph/speaker contract;
                 # unrelated Kokoro/Misaki models keep their existing player.
                 or (sample_rate == 24000 and mesm_level(metadata) is not None)
                 or (sample_rate == 24000 and apptor_owned(metadata, voice.language)))
        key = (sample_rate, 'sonata-owned') if owned else sample_rate
        if key not in self._players:
            self._players[key] = (create_wave_player(sample_rate, owned=True) if owned
                                  else create_wave_player(sample_rate))
        return self._players[key]

    def _get_player_for_voice(self, voice):
        # Installed voices are discovered from metadata, but engine-specific
        # properties such as sample rate are initialized by load(). A voice
        # selected temporarily by LangChangeCommand may never have been the
        # user's manual Variant, so initialize it before choosing its player.
        if not hasattr(voice, "sample_rate"):
            voice.load()
        return self._get_or_create_player(voice.sample_rate, voice)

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
        from . import selector_policy
        # Accept old saved underlying model IDs during the test-build migration.
        old_config = SonataConfig[value] if value in SonataConfig else {}
        legacy_voice = selector_policy.legacy_voice(self.voices,value,old_config.get('variant'),self.tts.speech_options.voice) or silero_selection.legacy_voice(self.voices, value, old_config.get('variant')) or legacy_inflect_voice(self.voices, value)
        # A new artifact family key is not a legacy profile request: restore
        # its saved language rather than discovery's first language.
        if legacy_voice is not None and value == legacy_voice.family_key:
            legacy_voice = None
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
        self._selector_exact_entry=old_value
        try:self._set_variant(variant)
        finally:del self._selector_exact_entry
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

    def _bind_pocket_parameters(self):
        # Bind the former global preference once to a genuine MANUAL selection,
        # not a queued language span or whichever model happens to synthesize.
        voice = self.tts.speech_options.voice
        if voice.metadata.get('engine') != 'pocket_native':
            return
        import sonata_pocket_parameters as parameters
        from .tts_system import _POCKET_PARAMETER_FILE
        try:
            parameters.bind_legacy(_POCKET_PARAMETER_FILE, voice.metadata)
        except (OSError, ValueError, TypeError):
            log.warning('Pocket parameter migration deferred;original settings preserved')

    def _set_variant(self, value):
        from . import selector_policy
        target=selector_policy.select_variant(self,value,SonataConfig)
        if target is None:
            return
        voice = self.tts.speech_options.voice
        self._sync_stock_compat()
        self._bind_pocket_parameters()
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
            if silero_selection.is_silero(representative):
                display_name += ' [' + family_key.removeprefix('silero-model-')[:8] + ']'
            if (representative.properties.get("engine") != "supertonic"
                    and not silero_selection.is_silero(representative)
                    and getattr(representative,'metadata',{}).get('catalog_id') != SERBSKI_ID
                    and family_key not in ('kale-english','phonon-english')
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
        from . import selector_policy
        value=selector_policy.speaker_alias(self.tts.speech_options.voice,value)
        from sonata_kokoro11_speakers import REMOVED_NAME, removed_speaker
        voice = self.tts.speech_options.voice
        if (value == REMOVED_NAME and value not in voice.speaker_names
                and removed_speaker(voice.metadata, voice.location, value)):
            log.warning("Kokoro 1.1 speaker %s is absent from the model; speaker selection was left alone.", value)
            return
        try:
            selector_policy.speaker_route(self,value)
            self.tts.speaker = value
            family_config = SonataConfig.setdefault(self.voice, {})
            family_config["speaker"] = value
            SonataConfig.setdefault(self.tts.speech_options.voice.key, {})["speaker"] = value
        except SpeakerNotFoundError:
            if (hasattr(self.tts.speech_options.voice,'_phonon_choices') or
                    getattr(self.tts.speech_options.voice,'metadata',{}).get('pipeline')=='phonon_public_native'):
                _report_unsupported_silero_segment(grpc_client.PhononBankRequestError('Unknown explicit Phonon speaker'))
                raise
            family_config = SonataConfig.setdefault(self.voice, {})
            family_config["speaker"] = self.tts.speaker
            SonataConfig.setdefault(
                self.tts.speech_options.voice.key,
                {},
            )["speaker"] = self.tts.speaker
        if silero_selection.is_silero(self.tts.speech_options.voice):
            silero_selection.remember(SonataConfig, self.tts.speech_options.voice)
        else:selector_policy.remember(SonataConfig,self.tts.speech_options.voice)

    def _get_availableSpeakers(self):
        from . import selector_policy
        combined=selector_policy.available_speakers(self)
        if combined is not None:return {key:VoiceInfo(key,label,None) for key,label in combined.items()}
        voice=self.tts.speech_options.voice
        if hasattr(voice,'_phonon_choices'):
            return {key:VoiceInfo(key,voice.speakers[speaker],None) for key,speaker in voice._phonon_choices.items()}
        identity=getattr(self.tts.speech_options.voice,'metadata',{}).get('catalog_id')
        return {spk: VoiceInfo(spk, speaker_display_name(identity,spk), None) for spk in self.tts.get_speakers()}

    def refreshModels(self, changedRoot=None):
        """Manager/main thread only; preserve manual choice and request APIs."""
        from . import model_inventory
        count = model_inventory.refresh(self,
            SonataTextToSpeechSystem.load_piper_voices_from_nvda_config_dir,
            grpc_client, changedRoot)
        update_displaied_params_on_voice_change(self, model_inventory=True)
        return count

    def refreshPhononVoices(self):
        """Refresh only the local31M bank shelf;never select the new bank."""
        voice=self.tts.speech_options.voice
        from .phonon_banks import selected
        if not selected(getattr(voice,'metadata',{})):return False
        self.cancel();voice.load()
        with suppress(AttributeError):del self._availableSpeakers
        if voice.speaker not in voice._phonon_choices:
            _report_unsupported_silero_segment(grpc_client.PhononBankRequestError('Previously selected bank is unavailable'))
            return False
        self.tts.speech_options._speaker=voice.speaker
        try:update_displaied_params_on_voice_change(self)
        except Exception:log.exception('Failed to refresh Phonon Speaker settings')
        return True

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
