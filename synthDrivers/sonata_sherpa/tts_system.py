# coding: utf-8

# Copyright (c) 2023 Musharraf Omer
# This file is covered by the GNU General Public License.

import copy
import json
import logging
import operator
import os
import re
import sys
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional, Sequence

import globalVars
from languageHandler import normalizeLanguage

from . import _spokenWords
from . import grpc_client
from . import rate_processing
from . import fixed_digit_clips
from . import fixed_letter_clips
from . import african_numbers
from .const import *
from .voice_grouping import INFLECT_V3_FAMILY, INFLECT_V3_MODELS, voice_display_name
from . import selector_policy

_ADDON_ROOT = Path(__file__).resolve().parents[2]
_LIBS_DIR = _ADDON_ROOT / "libs"
if os.fspath(_LIBS_DIR) not in sys.path:
    sys.path.insert(0, os.fspath(_LIBS_DIR))

from .text_boundaries import safe_cut
from sonata_kokoro_japanese import profile_ready as japanese_kokoro_ready, selected as japanese_kokoro

_POCKET_CHUNK_TARGET = 180
_POCKET_CHUNK_MAX = 220
_POCKET_BOUNDARY_RE = re.compile(r"(?<=[.!?…;:,])\s+")

_POCKET_PARAMETER_DEFAULTS = {
    "temperature": 0.1,
    "lsd_steps": 4,
    "eos_threshold": -2.0,
}
_POCKET_LEGACY_PARAMETER_DEFAULTS = {
    "temperature": 0.7,
    "lsd_steps": 1,
    "eos_threshold": -2.0,
}
_SUPERTONIC_LANGUAGE_VARIANTS = {
    "en":"English", "ko":"Korean", "ja":"Japanese", "ar":"Arabic",
    "bg":"Bulgarian", "cs":"Czech", "da":"Danish", "de":"German",
    "el":"Greek", "es":"Spanish", "et":"Estonian", "fi":"Finnish",
    "fr":"French", "hi":"Hindi", "hr":"Croatian", "hu":"Hungarian",
    "id":"Indonesian", "it":"Italian", "lt":"Lithuanian", "lv":"Latvian",
    "nl":"Dutch", "pl":"Polish", "pt":"Portuguese", "ro":"Romanian",
    "ru":"Russian", "sk":"Slovak", "sl":"Slovenian", "sv":"Swedish",
    "tr":"Turkish", "uk":"Ukrainian", "vi":"Vietnamese",
}
_POCKET_PARAMETER_FILE = Path(globalVars.appArgs.configPath) / "sonataSherpaVoices" / "pocketParameters.json"

def _load_pocket_parameters(bundle=None, metadata=None):
    """Load only this exact model/variant's saved generation preferences."""
    if not bundle:
        return dict(_POCKET_LEGACY_PARAMETER_DEFAULTS)
    import sonata_pocket_parameters as parameters
    return parameters.load(_POCKET_PARAMETER_FILE, metadata or dict(engine='pocket_native', pocket_bundle=bundle))

def _split_pocket_text(text, target_chars=_POCKET_CHUNK_TARGET, max_chars=_POCKET_CHUNK_MAX):
    """Split text into PocketTTS-safe requests without making speech choppy.

    Pocket's native autoregressive model can fail on very long requests.  Prefer
    punctuation boundaries, collect short comma-separated phrases into useful
    chunks, and fall back to whitespace only when a single span is still too
    long.
    """
    text = " ".join(str(text).split())
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    def split_oversized(span):
        parts = []
        remaining = span.strip()
        while len(remaining) > max_chars:
            cut = safe_cut(remaining, max_chars)
            parts.append(remaining[:cut].strip())
            remaining = remaining[cut:].strip()
        if remaining:
            parts.append(remaining)
        return parts

    spans = []
    for span in _POCKET_BOUNDARY_RE.split(text):
        if len(span) > max_chars:
            spans.extend(split_oversized(span))
        elif span:
            spans.append(span)

    chunks = []
    current = ""
    for span in spans:
        candidate = span if not current else f"{current} {span}"
        if current and len(candidate) > max_chars:
            chunks.append(current)
            current = span
        else:
            current = candidate

        # A complete sentence is already a good request.  For lists and other
        # punctuation-heavy text, keep collecting until the target size.
        if current and (len(current) >= target_chars or current.endswith((".", "!", "?", "…"))):
            chunks.append(current)
            current = ""

    if current:
        chunks.append(current)
    return chunks

class VoiceNotFoundError(LookupError):
    pass


class SpeakerNotFoundError(LookupError):
    pass


def _voice_family_metadata(metadata, key, name, language):
    """Return stable Voice-family and Variant identities for an installed model."""
    catalog_id = str(metadata.get("catalog_id", key))
    display_language = str(metadata.get("display_language", language))
    quality = str(metadata.get("quality", "Default"))
    name = voice_display_name(catalog_id, name)
    selected=selector_policy.metadata(metadata,key,name,language)
    if selected is not None:return selected
    if metadata.get('pipeline') == 'kale_nano_onnx' and catalog_id == 'kale-tts-1-nano-en-int8':
        return catalog_id, name, metadata['kale_variant'], display_language
    if metadata.get('pipeline') == 'kale_tiny_onnx' and catalog_id == 'kale-tts-1-tiny-en-int8':
        return catalog_id, name, metadata['kale_variant'], display_language
    if metadata.get('pipeline') == 'klein_onnx':
        return catalog_id, 'Klein Flash', metadata['lightweight_language'], display_language
    if catalog_id in INFLECT_V3_MODELS:
        variant = INFLECT_V3_MODELS[catalog_id]
        return INFLECT_V3_FAMILY, 'Inflect v3', variant, variant.title()
    if catalog_id == "kokoro-paradee-8m-en-int8":
        if metadata.get('paradee_language'):
            language_id=metadata['paradee_language']
            return catalog_id,'Paradee 8M',('8m-int8-fixed-voice-native-misaki' if language_id=='en' else language_id),display_language
        # Human-readable quality/version text must not invalidate existing NVDA
        # profiles when the one installed Paradee model gains more speakers.
        return catalog_id, name, "8m-int8-fixed-voice-native-misaki", quality
    if metadata.get("pipeline") == "vifasttts_onnx" and catalog_id == "vifasttts-ngochuyen-base-vi":
        # Add an independently installed model to the existing Small family.
        # Small's family ID and generic small-fp32 Variant key stay unchanged.
        return "vifasttts-ngochuyen-small-vi", "ViFastTts Ngọc Huyền", "base-fp32", quality
    if metadata.get("pipeline") == "paradis_onnx":
        precision = str(metadata["model_variant_id"])
        return catalog_id, name, precision, precision.upper()

    if metadata.get("engine") == "pocket_native":
        if metadata.get('pocket_family')=='africa':
            return catalog_id,'Africa TTS Big Fast',str(metadata['africa_language']),display_language
        if metadata.get("pocket_route"):
            route = metadata["pocket_route"]
            return catalog_id, name, route, {"standard": "Big", "fast": "Big Fast"}[route]
        bundle = str(metadata.get("pocket_bundle") or "")
        if bundle == "english_2026-04" or (metadata.get("pocket_size") and language.split('_')[0]=='en'):
            size = metadata.get("pocket_size", "big")
            label = {"big-standard": "Big", "big": "Big Fast", "big-very-fast": "Big Very Fast", "small": "Small", "very-small": "Very small"}[size]
            return "pocket-tts-native", "Pocket English", size, label
        # Each other catalog entry is its own model, not an English variant.
        return catalog_id, name, "default", "Big"

    if metadata.get("engine") == "silero":
        from . import silero_selection
        model = str(metadata.get("shared_model_id") or catalog_id)
        return silero_selection.family(metadata), "Silero " + model.removeprefix("silero-").replace("_", " "), language, display_language

    if metadata.get("engine") == "supertonic" and metadata.get("language_variant_id"):
        return (
            catalog_id,
            name,
            str(metadata["language_variant_id"]),
            str(metadata.get("language_variant_name") or language),
        )

    if metadata.get("engine") == "glowtts" and metadata.get("vocoder_variant_id"):
        return (
            catalog_id,
            name,
            str(metadata["vocoder_variant_id"]),
            str(metadata.get("vocoder_variant_name") or metadata["vocoder_variant_id"]),
        )

    if metadata.get("engine") == "fastpitch" and metadata.get("model_variant_id"):
        return (
            catalog_id,
            name,
            str(metadata["model_variant_id"]),
            str(metadata.get("model_variant_name") or metadata["model_variant_id"]),
        )

    tuga_kokoro = re.match(r"^phoonnx-tuga-kokoro-pt-(tuga|alex|santa|adam)$", catalog_id)
    if tuga_kokoro:
        style = tuga_kokoro.group(1)
        return (
            "phoonnx-tuga-kokoro-pt",
            "Tuga Kokoro Portuguese",
            style,
            style.title(),
        )

    kokoro = re.match(r"^(kokoro-multi-lang-v\d+_\d+)-([a-z]{2})$", catalog_id)
    if kokoro:
        version = kokoro.group(1).rsplit("-v", 1)[1].replace("_", ".")
        return kokoro.group(1), f"Kokoro {version} Full", kokoro.group(2), display_language

    kitten2=re.fullmatch(r"kitten2-(pico|nano|mini)-([a-z]{2})",catalog_id)
    if kitten2:
        size,language=kitten2.groups()
        return "kitten2-"+language,"Kitten 2 "+display_language,size,size.title()

    kitten = re.match(
        r"^kitten-(nano|micro|mini)-([a-z]{2})-v(\d+)_(\d+)(?:-(fp16|fp32|int8))?$",
        catalog_id,
    )
    if kitten:
        size, lang, major, minor, precision = kitten.groups()
        family = f"kitten-{lang}-v{major}_{minor}"
        family_name = f"Kitten {int(major)}.{int(minor)}"
        variant = f"{size}-{precision or 'fp32'}"
        variant_name = f"{size.title()} {(precision or 'fp32').upper()}"
        return family, family_name, variant, variant_name

    piper = re.match(r"^(vits-piper-.+)-(x_low|low|medium|high)$", catalog_id)
    if piper:
        quality_id = piper.group(2)
        return piper.group(1), name, quality_id, quality_id.replace("_", " ").title()

    inflect = re.match(r"^vits-inflect-([a-z]{2})-(nano|micro)-v(\d+)$", catalog_id)
    if inflect:
        lang, size, version = inflect.groups()
        return (
            f"vits-inflect-{lang}-v{version}",
            f"Inflect v{version}",
            size,
            size.title(),
        )

    melo = re.match(r"^vits-melo-tts-(en|zh_en)$", catalog_id)
    if melo:
        variant = melo.group(1)
        variant_name = "English" if variant == "en" else "Chinese-English"
        return "vits-melo-tts", "Melo TTS", variant, variant_name

    optispeech = re.match(
        r"^optispeech-(lightspeech|convnext)-en-us-(emily|mike)$",
        catalog_id,
    )
    if optispeech:
        architecture, speaker = optispeech.groups()
        variant_name = "LightSpeech" if architecture == "lightspeech" else "ConvNeXt"
        return (
            f"optispeech-{speaker}-en-us",
            f"OptiSpeech {speaker.title()}",
            architecture,
            variant_name,
        )

    sanotts = re.match(r"^sanotts-(amy)-(1p1m|1p46m|1p8m)$", catalog_id)
    if sanotts:
        speaker, size = sanotts.groups()
        variant_names = {
            "1p1m": "Compact 1.1M",
            "1p46m": "Standard 1.46M",
            "1p8m": "Large 1.8M",
        }
        return "sanotts-amy", "sanoTTS Amy", size, variant_names[size]

    sanotts_pair = re.match(
        r"^sanotts-(cs-jirka|de-thorsten|es-davefx|it-serena|pt-cadu|"
        r"ro-mihai|ru-irina|tr-dfki)-(0p51m|1p56m|1p57m)$",
        catalog_id,
    )
    if sanotts_pair:
        speaker, size = sanotts_pair.groups()
        speaker_name = speaker.split("-", 1)[1]
        return (
            "sanotts-" + speaker,
            "sanoTTS " + speaker_name.title(),
            size,
            "Tiny 0.51M" if size == "0p51m" else quality,
        )

    if catalog_id in ("sanotts-heart", "sanotts-heart-nano"):
        variant = "nano" if catalog_id.endswith("-nano") else "standard"
        return "sanotts-heart-family", "sanoTTS Heart", variant, quality

    pocket = re.match(r"^pocket-tts-native-(.+)-int8$", catalog_id)
    if pocket:
        bundle = pocket.group(1)
        variant_name = {
            "english_2026-04": "English Latest 2026-04",
            "english_2026-09": "English Latest 2026-09",
            "french-24l": "French Quality 24-layer",
            "german": "German Fast",
            "german-24l": "German Quality 24-layer",
            "italian": "Italian Fast",
            "italian-24l": "Italian Quality 24-layer",
            "portuguese": "Portuguese Fast",
            "portuguese-24l": "Portuguese Quality 24-layer",
            "spanish": "Spanish Fast",
            "spanish-24l": "Spanish Quality 24-layer",
        }.get(bundle, quality)
        return "pocket-tts-native", "PocketTTS", bundle, variant_name
    if catalog_id == "pocket-tts-native-int8":
        return "pocket-tts-native", "PocketTTS", "english-legacy", "English Legacy"

    variant_id = re.sub(r"[^a-z0-9]+", "-", quality.casefold()).strip("-") or "default"
    return catalog_id, name, variant_id, quality


@dataclass
class Scales:
    length_scale: float
    noise_scale: float
    noise_w: float


class AudioProvider(ABC):
    @abstractmethod
    def generate_audio(self) -> bytes:
        """Generate audio."""


class SilenceProvider(AudioProvider):
    __slots__ = ["time_ms", "sample_rate"]

    def __init__(self, time_ms, sample_rate):
        self.time_ms = time_ms
        self.sample_rate = sample_rate

    def generate_audio(self):
        """Generate silence (16-bit mono at sample rate)."""
        num_samples = int((self.time_ms / 1000.0) * self.sample_rate)
        return bytes(num_samples * 2)


class SpeechProvider(AudioProvider):
    """A pending request to speak some text."""

    __slots__ = ["text", "speech_options", "pocket_low_latency", "fixed_digit", "character_mode"]

    def __init__(self, text, speech_options, pocket_low_latency=False, fixed_digit=None, *, character_mode=False):
        self.text = text
        self.speech_options = speech_options
        self.pocket_low_latency = bool(pocket_low_latency)
        self.fixed_digit = fixed_digit
        self.character_mode = bool(character_mode)

    async def generate_audio(self):
        if self.fixed_digit is not None:
            return await self.speech_options.speak_text(
                self.text, pocket_low_latency=self.pocket_low_latency,
                fixed_digit=dict(self.fixed_digit),
            )
        return await self.speech_options.speak_text(
            self.text,
            pocket_low_latency=self.pocket_low_latency,
            **({'character_mode': True} if self.character_mode else {}),
        )


class EspeakFallbackVoice:
    """A temporary unsupported-language voice backed by NVDA's eSpeak."""

    sample_rate = 22050
    properties = {"engine": "espeak"}
    _language_catalog = {}

    def __init__(self, language, fallback_voice):
        self.language = normalizeLanguage(str(language)) or str(language)
        self.key = f"espeak-fallback-{self.language}"
        self.name = f"eSpeak fallback ({self.language})"
        self.family_key = "espeak-fallback"
        self.supported_languages = (self.language,)
        self.fallback_voice = fallback_voice

    def load(self):
        return

    @staticmethod
    def is_available():
        nvda_synth_dir = Path(globalVars.appDir) / "synthDrivers"
        return (
            (nvda_synth_dir / "espeak.dll").is_file()
            and (nvda_synth_dir / "espeak-ng-data").is_dir()
        )

    @classmethod
    def supports_language(cls, language):
        """Read the paired installed data once;never initialize NVDA's synth.

        A DLL/data-directory check alone cannot establish voice availability.
        Dialects may fall back to their explicitly declared base language.
        """
        tag=str(language or '').replace('_','-').casefold()
        if not re.fullmatch(r'[a-z]{2,3}(?:-[a-z0-9]{2,8})*',tag):return False
        root=Path(globalVars.appDir)/'synthDrivers/espeak-ng-data/lang'
        key=str(root)
        if key not in cls._language_catalog:
            codes=set();size=0;count=0
            try:
                for path in root.rglob('*'):
                    if not path.is_file() or path.is_symlink():continue
                    count+=1;size+=path.stat().st_size
                    if count>512 or path.stat().st_size>16384 or size>1024*1024:
                        codes.clear();break
                    for line in path.read_text(encoding='utf8').splitlines():
                        parts=line.split()
                        if len(parts)>=2 and parts[0]=='language':codes.add(parts[1].casefold())
            except (OSError,UnicodeError):codes.clear()
            if len(cls._language_catalog)>=2:cls._language_catalog.clear()
            cls._language_catalog[key]=frozenset(codes)
        codes=cls._language_catalog[key]
        return tag in codes or tag.split('-',1)[0] in codes

    async def synthesize(
        self,
        text,
        rate,
        volume,
        pitch,
        sentence_silence_ms,
    ):
        nvda_synth_dir = Path(globalVars.appDir) / "synthDrivers"
        name_profile = getattr(self, "_danish_name_profile", None)
        stream = grpc_client.speak_espeak(
            text=text,
            language=self.language,
            espeak_dll=nvda_synth_dir / "espeak.dll",
            espeak_data_parent=nvda_synth_dir,
            volume=volume,
            appended_silence_ms=sentence_silence_ms,
            **({"danish_name_profile": name_profile} if name_profile else {}),
        )
        async for result in stream:
            yield result.wav_samples


class DanishLetterNameVoice(EspeakFallbackVoice):
    """Exact Coqui singleton name fallback;ordinary eSpeak stays unchanged."""

    def __init__(self, language, fallback_voice):
        super().__init__(language, fallback_voice)
        from .danish_letter_names import PROFILE
        self._danish_name_profile = PROFILE
        self.key = "danish-coqui-letter-name"


@dataclass
class SonataVoice:
    key: str
    name: str
    language: str
    description: str
    location: str
    supported_languages: tuple = field(default_factory=tuple)
    family_key: str = ""
    family_name: str = ""
    variant_key: str = ""
    variant_name: str = ""
    properties: Optional[Mapping[str, int]] = field(default_factory=dict)
    remote_id: str = None
    supports_streaming_output: bool = False

    @classmethod
    def from_path(cls, path, config_name="voice.json", voice_key=None, metadata_override=None):
        path = Path(path)
        key = voice_key or path.name
        config_path = path / config_name
        if not config_path.exists():
            raise ValueError(f"Invalid voice path: {path}")
        import json
        metadata = json.loads(config_path.read_text(encoding="utf-8"))
        if metadata_override:
            metadata.update(metadata_override)
        from ._spokenWords.serbski_dsb_spelling import bind as bind_serbski_spelling
        bind_serbski_spelling(metadata, path)
        raw_language = metadata.get("language", "en_US")
        catalog_id = str(metadata.get("catalog_id", key))
        if catalog_id == "vits-melo-tts-zh_en":
            raw_language = "zh_CN"
            metadata.setdefault("languages", ("zh_CN", "en_US"))
        elif normalizeLanguage(str(raw_language)) == "und":
            piper_language = re.match(
                r"^vits-piper-([a-z]{2,3}(?:_[A-Za-z]{2})?)-",
                catalog_id,
            )
            if piper_language:
                raw_language = piper_language.group(1)
        primary_language = normalizeLanguage(str(raw_language)) or "en_US"
        supported_languages = []
        for language in metadata.get("languages", (primary_language,)):
            normalized = normalizeLanguage(str(language))
            if normalized and normalized not in supported_languages:
                supported_languages.append(normalized)
        if primary_language not in supported_languages:
            supported_languages.insert(0, primary_language)
        if metadata.get('engine') == 'silero':
            from . import silero_selection
            silero_selection.bind_metadata(metadata, path)
        from . import tuga_profile
        tuga_profile.bind(metadata,path)
        family_key, family_name, variant_key, variant_name = _voice_family_metadata(
            metadata,
            key,
            metadata.get("name", key),
            primary_language,
        )
        voice = cls(
            key=key,
            name=metadata.get("name", key),
            language=primary_language,
            description=metadata.get("description", metadata.get("engine", "sherpa-onnx")),
            location=path,
            supported_languages=tuple(supported_languages),
            family_key=family_key,
            family_name=family_name,
            variant_key=variant_key,
            variant_name=variant_name,
            properties={"quality": metadata.get("quality", "standard"), "engine": metadata.get("engine", "vits")},
        )
        voice.metadata = metadata
        # Model alphabets, not language labels, determine literal Latin input.
        # Read declarations once; never load a model while planning speech.
        from .script_routing import inspect_latin_support, inspect_native_latin, inspect_native_words
        voice.latin_input_supported = inspect_latin_support(metadata, path)
        voice.native_latin_letters = inspect_native_latin(metadata, path)
        voice.native_input_words = inspect_native_words(metadata, path)
        voice.config_name = config_name
        return voice

    def load(self):
        try:
            self.config_path = self.location / getattr(self, "config_name", "voice.json")
        except StopIteration:
            raise RuntimeError(f"Could not load voice from `{os.fspath(self.location)}`")
        if self.properties.get("engine") == "pocket_native":
            metadata = getattr(self, "metadata", {})
            self.sample_rate = int(metadata.get("sample_rate", 24000))

            # A bank addition/removal can change every later numeric ID. Keep
            # the selected bank's discovery key BEFORE replacing either map:
            # ordinary speech may reload here before manager refresh runs.
            old_id = getattr(self, "_selected_speaker", None)
            old_bank = getattr(self, "_pocket_bank_paths", {}).get(old_id)
            old_name = getattr(self, "speakers", {}).get(old_id)

            # Pocket voice banks are user data, not a fixed model speaker table.
            # Scan the banks actually present each time the voice is loaded.  This
            # accepts banks installed with Sonata and banks made by the standalone
            # Pocket add-on in <NVDA config>\pocket_tts\voices.
            discovered = self._discover_pocket_banks()
            if not discovered:
                raise RuntimeError("PocketTTS has no voice banks installed")

            bank_paths = sorted(discovered.values(), key=lambda p: p.stem.casefold())
            self._pocket_bank_paths = {i: path for i, path in enumerate(bank_paths)}
            self.speakers = {
                i: path.stem.replace("_", " ").title()
                for i, path in self._pocket_bank_paths.items()
            }
            self.speaker_names = list(self.speakers.values())
            self.is_multi_speaker = True
            self.default_speaker = 0
            if old_bank is not None:
                self._selected_speaker = next((i for i, path in self._pocket_bank_paths.items()
                    if path.stem.casefold() == old_bank.stem.casefold()), self.default_speaker)
            elif old_name is not None:
                self._selected_speaker = next((i for i, name in self.speakers.items()
                    if name == old_name), self.default_speaker)
            else:
                self._selected_speaker = old_id if old_id in self.speakers else self.default_speaker
            model_dir = self.location / metadata.get("model_dir", "onnx")
            tokenizer = self.location / metadata.get("tokenizer", "tokenizer.model")
            voice_info = grpc_client.load_pocket_voice(
                voice_id=self.key,
                model_dir=model_dir,
                tokenizer_path=tokenizer,
                banks=self._pocket_bank_paths,
                speakers=self.speakers,
                parameters=_load_pocket_parameters(metadata.get("pocket_bundle")),
                sample_rate=self.sample_rate,
                speaker=self._selected_speaker,
                bundle=metadata.get("pocket_bundle"),
                runtime=metadata.get("pocket_runtime", "cpp"),
            ).result()
            self.supports_streaming_output = voice_info.supports_streaming_output
            self.remote_id = voice_info.voice_id
            self.default_scales = Scales(
                voice_info.synth_options.length_scale,
                voice_info.synth_options.noise_scale,
                voice_info.synth_options.noise_w,
            )
            return
        # The sherpa compatibility helper has one native model handle. Always
        # ensure this voice is active; ensure_voice reloads only when needed.
        voice_info = grpc_client.ensure_voice(os.fspath(self.config_path)).result()
        if voice_info is None:
            raise RuntimeError(f"Sherpa helper returned no metadata for `{self.config_path}`")
        self.remote_id = voice_info.voice_id
        self.supports_streaming_output = voice_info.supports_streaming_output
        default_synth_options = voice_info.synth_options
        self.default_scales = Scales(
            length_scale=default_synth_options.length_scale,
            noise_scale=default_synth_options.noise_scale,
            noise_w=default_synth_options.noise_w,
        )
        self.sample_rate = voice_info.audio.sample_rate
        self.speakers = voice_info.speakers
        self.speaker_names = list(self.speakers.values())
        self.is_multi_speaker = bool(self.speakers)
        from . import tuga_profile
        tuga_profile.bind_speakers(self)
        if self.is_multi_speaker:
            self.default_speaker = default_synth_options.speaker
            self._selected_speaker = int(self.default_speaker)
        else:
            self.default_speaker = None
            self._selected_speaker = None
        from . import phonon_banks
        if phonon_banks.selected(getattr(self,'metadata',{})):
            shelf=Path(globalVars.appArgs.configPath)/phonon_banks.SHELF
            try:
                result=grpc_client.configure_phonon_banks(self.config_path,shelf)
                self.speakers={int(k):v for k,v in result['speakers'].items()}
            except (ValueError,OSError) as error:
                raise grpc_client.PhononBankRequestError('Phonon bank discovery failed') from error
            self._phonon_choices={phonon_banks.choice(i):i for i in self.speakers}
            self.speaker_names=list(self._phonon_choices)
            self.is_multi_speaker=True;self.default_speaker=0
            self._selected_speaker=getattr(self,'_phonon_selected',0)

    def prepare(self, hint_epoch=None):
        """Hint only: prepare installed weights without selecting this voice."""
        if self.properties.get("engine") != "pocket_native":
            path = self.location / getattr(self, "config_name", "voice.json")
            return grpc_client.ensure_voice(path, _prepare=True, _hint_epoch=hint_epoch).result()
        metadata = getattr(self, "metadata", {})
        banks = {i:p for i,p in enumerate(sorted(self._discover_pocket_banks().values(), key=lambda p:p.stem.casefold()))}
        if not banks:
            return False
        speakers = {i:p.stem.replace("_", " ").title() for i,p in banks.items()}
        return grpc_client.load_pocket_voice(
            voice_id=self.key, model_dir=self.location/metadata.get("model_dir", "onnx"),
            tokenizer_path=self.location/metadata.get("tokenizer", "tokenizer.model"),
            banks=banks, speakers=speakers, parameters=_load_pocket_parameters(metadata.get("pocket_bundle")),
            sample_rate=int(metadata.get("sample_rate", 24000)),
            speaker=getattr(self, "_selected_speaker", 0), bundle=metadata.get("pocket_bundle"),
            runtime=metadata.get("pocket_runtime", "cpp"), _prepare=True, _hint_epoch=hint_epoch,
        ).result()

    def _discover_pocket_banks(self, excluded_paths=()):
        excluded = {
            os.path.normcase(os.path.abspath(os.fspath(path)))
            for path in excluded_paths
        }
        metadata = getattr(self, "metadata", {})
        package_voices_dir = self.location / metadata.get('voice_bank_dir', 'voices')
        if not package_voices_dir.resolve().is_relative_to(Path(self.location).resolve()):
            raise ValueError('Pocket voice library escapes its installed model')
        bundle_voices_dir = self.location / metadata.get("model_dir", "onnx") / "voices"
        legacy_user_voices_dir = Path(globalVars.appArgs.configPath) / "pocket_tts" / "voices"
        discovered = {}
        voices_dirs = [package_voices_dir, bundle_voices_dir]
        if not metadata.get('pocket_bank_upgrade')and(str(metadata.get("pocket_bundle") or "").startswith("english") or not metadata.get("pocket_bundle")):
            # English model revisions are interchangeable with the user's
            # existing English Pocket banks. Share banks installed with any
            # sibling English variant instead of requiring duplicate copies.
            import json
            for path in sorted(self.location.parent.glob("catalog-pocket-tts-native-english*-int8")):
                if path==self.location:continue
                descriptor=path/'voice.json'
                if descriptor.exists():
                    try:
                        if descriptor.stat().st_size>1024**2:continue
                        other=json.loads(descriptor.read_text('utf8'))
                        if not isinstance(other,dict)or other.get('pocket_bank_upgrade'):continue
                    except(OSError,ValueError):continue
                voices_dirs.append(path/'voices')
            voices_dirs.append(legacy_user_voices_dir)
        for voices_dir in voices_dirs:
            if not voices_dir.is_dir():
                continue
            bank_paths = list(voices_dir.glob("*.npy"))
            bank_paths.extend(voices_dir.glob("*.safetensors"))
            for bank_path in sorted(bank_paths, key=lambda path: path.name.casefold()):
                normalized = os.path.normcase(os.path.abspath(os.fspath(bank_path)))
                if normalized in excluded:
                    continue
                # A user bank with the same filename deliberately overrides the
                # packaged bank, matching normal user-configuration precedence.
                discovered[bank_path.stem.casefold()] = bank_path
        return discovered

    def refresh_pocket_voices(
        self,
        preferred_speaker=None,
        excluded_paths=(),
        renamed_from=None,
        renamed_to=None,
    ):
        """Rescan banks and atomically switch the live helper to the new list."""
        if self.properties.get("engine") != "pocket_native":
            return False
        discovered = self._discover_pocket_banks(excluded_paths)
        if not discovered:
            raise RuntimeError("PocketTTS must retain at least one voice bank")
        bank_paths = sorted(discovered.values(), key=lambda path: path.stem.casefold())
        banks = {index: path for index, path in enumerate(bank_paths)}
        speakers = {
            index: path.stem.replace("_", " ").title()
            for index, path in banks.items()
        }
        old_speaker = self.speakers.get(
            getattr(self, "_selected_speaker", self.default_speaker),
            None,
        )
        if old_speaker == renamed_from and renamed_to in speakers.values():
            selected_name = renamed_to
        elif preferred_speaker in speakers.values():
            selected_name = preferred_speaker
        else:
            selected_name = old_speaker
        selected = next(
            (speaker_id for speaker_id, name in speakers.items() if name == selected_name),
            min(speakers),
        )
        # Automatic language speech/lookahead may leave another model active
        # while NVDA still selects Pocket. Reactivate through the normal load
        # path before the Pocket-only bank update. Resolve the old name above,
        # before load() can rediscover/reindex renamed or removed banks.
        self.load()
        voice_info = grpc_client.update_pocket_voices(
            self.remote_id,
            banks=banks,
            speakers=speakers,
            speaker=selected,
        ).result()
        self._pocket_bank_paths = banks
        self.speakers = speakers
        self.speaker_names = list(speakers.values())
        self.is_multi_speaker = True
        self.default_speaker = min(speakers)
        self._selected_speaker = int(voice_info.synth_options.speaker)
        return True

    @property
    def speaker(self):
        """Return the public speaker name expected by NVDA's string setting.

        Sherpa uses a numeric speaker ID internally, but NVDA persists the
        Speaker setting as text. Returning the numeric ID here causes Apply
        and OK to fail config validation after selecting a Kokoro speaker.
        """
        if hasattr(self,'_phonon_choices'):
            from .phonon_banks import choice
            return choice(self._selected_speaker)
        if self.is_multi_speaker:
            return self.speakers.get(self._selected_speaker, FALLBACK_SPEAKER_NAME)
        return FALLBACK_SPEAKER_NAME

    @speaker.setter
    def speaker(self, value):
        if hasattr(self,'_phonon_choices'):
            selected=self._phonon_choices.get(value) if isinstance(value,str) else value
            if selected not in self.speakers:raise SpeakerNotFoundError('Selected Phonon speaker unavailable')
            self._selected_speaker=self._phonon_selected=int(selected)
            if grpc_client.is_active(self.config_path):
                grpc_client.set_synth_options(self.remote_id,speaker=selected).result()
            return
        if self.is_multi_speaker:
            if isinstance(value, str):
                matches = [speaker_id for speaker_id, name in self.speakers.items() if name == value]
                if not matches:
                    raise SpeakerNotFoundError(f"Speaker `{value}` was not found")
                value = matches[0]
            self._selected_speaker = int(value)
            # Pocket carries the requested speaker with each utterance.  Do not
            # block NVDA on a separate helper round trip before short event
            # speech; the helper switches atomically when it receives speech.
            if self.properties.get("engine") != "pocket_native" and grpc_client.is_active(self.config_path):
                grpc_client.set_synth_options(self.remote_id, speaker=self._selected_speaker).result()

    @property
    def noise_scale(self):
        return grpc_client.get_synth_options(self.remote_id).result().noise_scale

    @noise_scale.setter
    def noise_scale(self, value):
        grpc_client.set_synth_options(self.remote_id, noise_scale=value).result()

    @property
    def length_scale(self):
        return grpc_client.get_synth_options(self.remote_id).result().length_scale

    @length_scale.setter
    def length_scale(self, value):
        grpc_client.set_synth_options(self.remote_id, length_scale=value).result()

    @property
    def noise_w(self):
        return grpc_client.get_synth_options(self.remote_id).result().noise_w

    @noise_w.setter
    def noise_w(self, value):
        grpc_client.set_synth_options(self.remote_id, noise_w=value).result()

    async def synthesize(
        self,
        text,
        rate,
        volume,
        pitch,
        sentence_silence_ms,
        speaker=None,
        pocket_low_latency=False,
        fixed_digit=None,
        *, character_mode=False,
    ):
        if (len(text) < 10) and (set(text.strip()).issubset(IGNORED_PUNCS)):
            return
        self.load()
        # Reactivate this model after switching among installed model families,
        # then apply the speaker belonging to this voice before generation.
        selected_speaker = self._selected_speaker
        if hasattr(self,'_phonon_choices'):
            requested=self.speaker if speaker is None else speaker
            if requested not in self._phonon_choices:
                raise grpc_client.PhononBankRequestError('Selected Phonon bank unavailable;no substitute was used')
            selected_speaker=self._phonon_choices[requested]
        elif self.is_multi_speaker and speaker is not None:
            from sonata_kokoro11_speakers import REMOVED_NAME, removed_speaker
            if (speaker == REMOVED_NAME and speaker not in self.speaker_names
                    and removed_speaker(self.metadata, self.location, speaker)):
                logging.getLogger(__name__).warning(
                    "Requested Kokoro 1.1 speaker %s is absent from the model.", speaker)
                return
            selected_speaker = next(
                (speaker_id for speaker_id, name in self.speakers.items() if name == speaker),
                selected_speaker,
            )
        if self.is_multi_speaker and self.properties.get("engine") != "pocket_native":
            grpc_client.set_synth_options(self.remote_id, speaker=selected_speaker).result()
        plan = rate_processing.create_plan(
            rate,
            pitch,
            self.properties.get("engine", "vits"),
        )
        parameters = None
        if self.properties.get("engine") == "pocket_native":
            parameters = _load_pocket_parameters(getattr(self, "metadata", {}).get("pocket_bundle"), self.metadata)
            if getattr(self,'metadata',{}).get('pocket_family')=='africa':
                # Routing is selected-voice metadata,not an editable generation
                # preference. The shared preferences reader intentionally emits
                # temperature/steps/EOS only;retain the helper's language contract.
                from sonata_africa import language as africa_language
                code=africa_language(self.metadata.get('pocket_bundle'))
                if not code or code!=self.metadata.get('africa_language'):
                    raise ValueError('Africa TTS selected language metadata mismatch')
                parameters['africa_language']=code
                parameters['africa_bank']=os.fspath(self._pocket_bank_paths[selected_speaker])
        elif self.properties.get("engine") == "supertonic":
            parameters = {"lang": str(getattr(self, "metadata", {}).get("lang") or self.language).replace("_", "-").split("-", 1)[0].casefold()}
        if character_mode:
            from .amharic_character_readings import selected as amharic_selected
            metadata = getattr(self, 'metadata', {})
            character_mode = japanese_kokoro(metadata) or amharic_selected(metadata, self.language)
        stream = grpc_client.speak(
            voice_id=self.remote_id,
            text=text,
            rate=rate_processing.native_rate_value(plan),
            volume=volume,
            pitch=50,
            appended_silence_ms=sentence_silence_ms,
            streaming=self.supports_streaming_output,
            parameters=parameters,
            playback_speed=plan.sonic_speed,
            model_engine=self.properties.get("engine", "vits"),
            speaker=(
                selected_speaker
                if (self.properties.get("engine") == "pocket_native" or hasattr(self,'_phonon_choices')
                    or getattr(self,'metadata',{}).get('pipeline')=='phonon_public_native')
                else None
            ),
            pocket_low_latency=pocket_low_latency,
            **({"fixed_digit": fixed_digit} if fixed_digit is not None else {}),
            **({'character_mode': True} if character_mode else {}),
        )
        try:
            async for ret in stream:
                yield ret.wav_samples
        finally:
            # This generator owns the client stream. Propagate consumer
            # closure even when paused at yield, rather than waiting for GC.
            await stream.aclose()


class SpeechOptions:
    __slots__ = ["voice", "_speaker", "rate", "volume", "pitch", "sentence_silence_ms"]

    def __init__(self, voice, speaker=None, rate=None, volume=None, pitch=None, sentence_silence_ms=None):
        self.voice = None
        self.set_voice(voice)
        self._speaker = speaker if speaker is not None else getattr(voice, "speaker", None)
        # NVDA may read/save the default properties without calling their
        # setters on a first activation. Queued snapshots must contain those
        # defaults too, not the original None sentinels hidden by the getters.
        self.rate = DEFAULT_RATE if rate is None else rate
        self.volume = DEFAULT_VOLUME if volume is None else volume
        self.pitch = DEFAULT_PITCH if pitch is None else pitch
        self.sentence_silence_ms = sentence_silence_ms

    def set_voice(self, voice: SonataVoice):
        voice.load()
        self.voice = voice
        self._speaker = getattr(voice, "speaker", None)

    @property
    def speaker(self):
        return self._speaker

    @speaker.setter
    def speaker(self, value):
        self.voice.speaker = value
        self._speaker = self.voice.speaker

    def copy(self):
        return copy.copy(self)

    async def speak_text(self, text, pocket_low_latency=False, fixed_digit=None, *, character_mode=False):
        arguments = (
            text,
            self.rate,
            self.volume,
            self.pitch,
            self.sentence_silence_ms,
        )
        if isinstance(self.voice, SonataVoice):
            return self.voice.synthesize(
                *arguments,
                speaker=self._speaker,
                pocket_low_latency=pocket_low_latency,
                **({"fixed_digit": fixed_digit} if fixed_digit is not None else {}),
                **({'character_mode': True} if character_mode else {}),
            )
        return self.voice.synthesize(*arguments)


class SonataTextToSpeechSystem:

    def __init__(
        self, voices: Sequence[SonataVoice], speech_options: SpeechOptions = None
    ):
        self.voices = voices
        if speech_options is not None:
            self.speech_options = speech_options
        else:
            try:
                voice = self.voices[0]
            except IndexError:
                raise VoiceNotFoundError("No Piper voices found")
            self.speech_options = SpeechOptions(voice=voice)

    @contextmanager
    def create_synthesis_context(self):
        """Reset speech params after each utterance."""
        old_speech_options = self.speech_options.copy()
        try:
            yield
        finally:
            self.speech_options = old_speech_options

    def shutdown(self):
        # NVDA calls this whenever a profile switches to another synthesizer.
        # Keep the external helper and its current model warm so switching back
        # only recreates the NVDA-side driver and WavePlayer. The helper exits
        # naturally when NVDA closes its pipe, or is replaced after a crash.
        pass

    @property
    def voice(self) -> str:
        """Get the current voice key"""
        return self.speech_options.voice.key

    @voice.setter
    def voice(self, new_voice: str):
        """Set the current voice key"""
        for voice in self.voices:
            if voice.key == new_voice:
                self.speech_options.set_voice(voice)
                return
        raise VoiceNotFoundError(
            f"A voice with the given key `{new_voice}` was not found"
        )

    @property
    def speaker(self) -> str:
        """Get the current speaker"""
        return self.speech_options.speaker or FALLBACK_SPEAKER_NAME

    @speaker.setter
    def speaker(self, new_speaker: str):
        if not self.speech_options.voice.is_multi_speaker:
            return
        if new_speaker == FALLBACK_SPEAKER_NAME:
            self.speech_options.speaker = self.speech_options.voice.speakers[0]
        elif new_speaker in self.speech_options.voice.speaker_names:
            self.speech_options.speaker = new_speaker
        else:
            raise SpeakerNotFoundError(f"Speaker `{new_speaker}` was not found")

    @property
    def language(self) -> str:
        """Get the current voice language"""
        return self.speech_options.voice.language

    @language.setter
    def language(self, new_language: str):
        """The reported language follows the manually selected model."""
        return

    @property
    def volume(self) -> float:
        """Get the current volume in [0, 100]"""
        if self.speech_options.volume is None:
            return DEFAULT_VOLUME
        return self.speech_options.volume

    @volume.setter
    def volume(self, new_volume: float):
        """Set the current volume in [0, 100]"""
        self.speech_options.volume = new_volume

    @property
    def rate(self) -> float:
        """Get the current speaking rate in [0, 100]"""
        if self.speech_options.rate is None:
            return DEFAULT_RATE
        return self.speech_options.rate

    @rate.setter
    def rate(self, new_rate: float):
        """Set the current speaking rate in [0, 100]"""
        self.speech_options.rate = new_rate

    @property
    def pitch(self) -> float:
        """Get the current speaking pitch in [0, 100]"""
        if self.speech_options.pitch is None:
            return DEFAULT_PITCH
        return self.speech_options.pitch

    @pitch.setter
    def pitch(self, new_pitch: float):
        """Set the current speaking pitch in [0, 100]"""
        self.speech_options.pitch = new_pitch

    def get_voices(self):
        return self.voices

    def get_speakers(self):
        if self.speech_options.voice.is_multi_speaker:
            return self.speech_options.voice.speaker_names
        else:
            return [
                FALLBACK_SPEAKER_NAME,
            ]

    def create_speech_provider(self, text, voice=None, pocket_low_latency=False, character_mode=False,
                               protected_fragment=False, number_language=None):
        options = self.speech_options.copy()
        if voice is not None:
            # Do not load or persist a temporary automatic-language voice here.
            # SonataVoice.synthesize loads the correct helper model when this
            # queued request actually runs.
            options.voice = voice
            if voice is not self.speech_options.voice and voice.properties.get('engine') == 'silero':
                # A temporary language span must use that artifact/language's
                # exact choice, not the manual language's copied speaker name.
                from . import silero_selection
                from ._config import SonataConfig
                options._speaker = silero_selection.saved_speaker(SonataConfig, voice, legacy=True)
            elif voice is not self.speech_options.voice:
                from . import phonon_banks
                if phonon_banks.selected(getattr(voice,'metadata',{})):
                    # Do not copy another model's speaker label or load a bank
                    # while planning. None defers to this Phonon voice's own
                    # validated saved choice at actual synthesis time.
                    options._speaker = None
        # NVDA/First already decide which punctuation names to speak. Native
        # frontends may retain a dash for prosody even at symbol level NONE;
        # naming it here would override that choice in Pocket and other engines.
        # The strict Silero boundary retains its separately validated protection.
        metadata=getattr(options.voice, "metadata", {})
        # Preserve an explicit numeric-policy veto,not a manually maintained
        # family list. Compatible renderers and selected symbol policy stay
        # intact; Africa fixed audio/grammar retains its separate ownership.
        preparation_language = (options.voice.language if metadata.get('pocket_family') == 'africa'
            else _spokenWords.numeric_context_language(options.voice.language, number_language))
        fixed_digit = None if protected_fragment else (fixed_letter_clips.request_token(text,metadata,character_mode=character_mode)
                       or fixed_digit_clips.request_token(text,metadata))
        if fixed_digit is None:
            if not protected_fragment:
                text = african_numbers.prepare(text, getattr(options.voice, "metadata", {}))
                # This exact model cannot recover decimal/sign meaning after
                # generic digit fallback. Prepare only its verified finite
                # fields at the existing original-text owner,not in the helper.
                if metadata.get('pipeline')=='ovoz_onnx':
                    from . import ovoz_numbers
                    if ovoz_numbers.selected(metadata, options.voice.language):
                        text=ovoz_numbers.prepare(text,preparation_language)
                if metadata.get('pipeline')=='vekol_onnx':
                    from . import vekol_text
                    if vekol_text.selected(metadata,options.voice.language,number_language):
                        text=vekol_text.prepare_digits(text)
            # An exact model-scoped dictionary-literal route binds its own
            # ephemeral renderer to these bytes. protected_fragment alone
            # is NOT this signal:other numeric-policy fragments retain their
            # existing digit-spelling safety pass.
            literal=(protected_fragment and getattr(options.voice,'_sonata_raw_dictionary_literal',None)==text)
            if not literal:
                text = _spokenWords.basic(
                    text, preparation_language,
                    symbol_language=options.voice.language,
                    name_symbols=getattr(options.voice, "properties", {}).get("engine") == "silero",
                    **({'numbers':False} if protected_fragment or
                       (character_mode and _spokenWords.locale_code(options.voice.language) in ('ha','sa')) else {}),
                )
        from . import amharic_character_readings
        return SpeechProvider(text, options, pocket_low_latency=pocket_low_latency,
                              fixed_digit=fixed_digit,
                              character_mode=bool(character_mode and not protected_fragment and
                                  (japanese_kokoro(metadata) or
                                   amharic_character_readings.selected(metadata, options.voice.language))))

    def create_break_provider(self, time_ms, voice=None):
        voice = voice or self.speech_options.voice
        return SilenceProvider(time_ms, voice.sample_rate)

    @classmethod
    def load_piper_voices_from_nvda_config_dir(cls):
        Path(SONATA_VOICES_DIR).mkdir(parents=True, exist_ok=True)
        return sorted(
            cls.load_voices_from_directory(SONATA_VOICES_DIR),
            key=operator.attrgetter("key"),
        )

    @classmethod
    def load_voices_from_directory(
        cls, voices_directory, *, directory_name_prefix="voice-"
    ):
        rv = []
        for directory in (d for d in Path(voices_directory).iterdir()
                          if d.is_dir() and not d.name.endswith(("-installing", ".staging"))
                          and not d.name.startswith(".")):
            try:
                config_path = directory / "voice.json"
                if not config_path.is_file():
                    continue
                import json
                metadata = json.loads(config_path.read_text(encoding="utf-8"))
                if japanese_kokoro(metadata) and not japanese_kokoro_ready(directory):
                    logging.getLogger(__name__).warning(
                        "Update Kokoro 1.0 Full Japanese in Sonata Voice Manager to enable speech")
                    continue
                language_variants = metadata.get("language_variants")
                if metadata.get("engine") == "supertonic" and not language_variants:
                    # Existing English-only installations already contain the
                    # multilingual model. Upgrade their metadata in memory;
                    # never require a second download or rewrite user data.
                    language_variants = _SUPERTONIC_LANGUAGE_VARIANTS
                if metadata.get("engine") == "supertonic" and isinstance(language_variants, dict) and language_variants:
                    for language_id, language_name in language_variants.items():
                        rv.append(SonataVoice.from_path(
                            directory,
                            voice_key=f"{directory.name}--language-{language_id}",
                            metadata_override={
                                "language": language_id,
                                "lang": language_id,
                                "languages": [language_id],
                                "name": "Supertonic 3",
                                "display_language": language_name,
                                "language_variant_id": language_id,
                                "language_variant_name": language_name,
                            },
                        ))
                    continue
                model_variants = metadata.get("variants")
                extra = metadata.get('pocket_english_extra_variants', {})
                if (metadata.get('engine') == 'pocket_native' and metadata.get('pocket_bundle') == 'english_2026-04'
                        and isinstance(model_variants, dict) and isinstance(extra, dict)
                        and isinstance(extra.get('big-very-fast'), dict)):
                    # Additive metadata stays invisible to older drivers on rollback.
                    expanded = {}
                    for key, value in model_variants.items():
                        expanded[key] = value
                        if key == 'big':
                            expanded['big-very-fast'] = extra['big-very-fast']
                    model_variants = expanded
                variants = model_variants or metadata.get("vocoder_variants")
                if isinstance(variants, dict) and variants:
                    for variant_id, variant in variants.items():
                        config_name = str(variant.get("config") or "")
                        if not config_name:
                            continue
                        rv.append(SonataVoice.from_path(
                            directory,
                            config_name=config_name,
                            voice_key=(
                                directory.name if (metadata.get("english_sizes") and variant_id == "big") or variant_id == metadata.get("pocket_primary_route") or variant_id == metadata.get('primary_variant') else f"{directory.name}--variant-{variant_id}"
                                if model_variants
                                else f"{directory.name}--vocoder-{variant_id}"
                            ),
                        ))
                    continue
                voice = SonataVoice.from_path(directory)
            except Exception as error:
                # One damaged or manually edited voice must not hide every
                # otherwise valid Sonata voice from NVDA's synthesizer list.
                logging.getLogger(__name__).warning('Skipping invalid Sonata model %s: %s',directory.name,error,exc_info=True)
                continue
            rv.append(voice)
        return rv
