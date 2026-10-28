# coding: utf-8
"""GlowTTS/Larynx ONNX inference for Sonata's persistent helper."""

import ctypes
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

# Load the one pure download module without importing a synthesizer or UI package.
import importlib.util as _https_importlib
import sys as _https_sys
_https_path = Path(__file__).resolve().parents[2] / "libs/sonata_https.py"
network = _https_sys.modules.get("_sonata_https")
if network is None:
    _https_spec = _https_importlib.spec_from_file_location("_sonata_https", _https_path)
    network = _https_importlib.module_from_spec(_https_spec)
    _https_sys.modules[_https_spec.name] = network
    _https_spec.loader.exec_module(network)
elif Path(network.__file__).resolve() != _https_path.resolve():
    raise ImportError("A different Sonata download module is loaded; restart required")

import numpy as np
import onnxruntime as ort
import gruut
import phonemes2ids


_INITIALIZE_DONT_EXIT = 0x8000
_AUDIO_OUTPUT_SYNCHRONOUS = 2
_CHARS_UTF8 = 1
_PHONEMES_IPA = 2


class GlowTTSEngine:
    def __init__(self, config_path, espeak_dll, espeak_data_parent):
        config_path = Path(config_path)
        self.root = config_path.parent
        self.config = json.loads(config_path.read_text(encoding="utf-8"))
        model_config = json.loads(
            (self.root / self.config.get("model_config", "config.json")).read_text(
                encoding="utf-8"
            )
        )
        self.symbols = {
            str(symbol): int(token_id)
            for symbol, token_id in model_config["phoneme_id_map"].items()
        }
        self.sample_rate = int(
            self.config.get("sample_rate")
            or (model_config.get("audio") or {}).get("sample_rate")
            or 22050
        )
        inference = model_config.get("inference") or {}
        self.default_noise_scale = float(inference.get("noise_scale", 0.667))
        self.default_length_scale = float(inference.get("length_scale", 1.0))
        self.language = str(self.config.get("lang") or "en-us")
        gruut_languages = self.config.get("gruut_languages")
        if gruut_languages:
            gruut_path = os.fspath((self.root / gruut_languages).resolve())
            self._ensure_gruut_language(Path(gruut_path))
            if gruut_path not in sys.path:
                sys.path.insert(0, gruut_path)
        self.phoneme_type = str(model_config.get("phoneme_type") or "espeak").casefold()
        self.is_larynx = (
            "larynx" in str(self.config.get("catalog_id", "")).casefold()
            or (
                self.phoneme_type == "gruut"
                and "#" in self.symbols
                and "|" in self.symbols
            )
        )
        self.use_gruut = self.phoneme_type == "gruut"
        self.use_graphemes = self.phoneme_type in {"grapheme", "graphemes", "text"}
        self.blank = model_config.get("blank")
        if self.is_larynx and "#" in self.symbols:
            self.blank = "#"
        self.bos = model_config.get("bos")
        self.eos = model_config.get("eos")
        self.use_eos_bos = bool(model_config.get("use_eos_bos", False))
        self.add_blank = bool(model_config.get("add_blank_char", False))
        self.blank_at_start = bool(model_config.get("blank_at_start", True))
        self.blank_at_end = bool(model_config.get("blank_at_end", True))
        self.blank_between = str(model_config.get("blank_between") or "")
        configured_separator = model_config.get("word_sep_token")
        self.word_separator = (
            configured_separator if configured_separator in self.symbols
            else "|" if "|" in self.symbols else None
        )
        self.espeak_dll = Path(espeak_dll) if espeak_dll else None
        self.espeak_data_parent = (
            Path(espeak_data_parent) if espeak_data_parent else None
        )
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            os.fspath(self.root / self.config.get("model", "model.onnx")),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        vocoder_path = (self.root / self.config["vocoder"]).resolve()
        if not vocoder_path.is_file():
            raise RuntimeError("The required GlowTTS vocoder is missing")
        self.vocoder = ort.InferenceSession(
            os.fspath(vocoder_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        vocoder_config_path = (
            self.root / self.config.get("vocoder_config", "vocoder.json")
        ).resolve()
        self.vocoder_config = {}
        if vocoder_config_path.is_file():
            self.vocoder_config = json.loads(
                vocoder_config_path.read_text(encoding="utf-8")
            )

    def _ensure_gruut_language(self, shared_root):
        language = str(self.config.get("gruut_language") or "").casefold()
        if not language:
            return
        destination = shared_root / f"gruut_lang_{language}"
        if (destination / "lexicon.db").is_file():
            return
        url = self.config.get("gruut_language_url")
        expected_hash = str(
            self.config.get("gruut_language_sha256") or ""
        ).casefold()
        if not url or not expected_hash:
            raise RuntimeError(
                f"GlowTTS has no repair source for {language} pronunciation data"
            )
        shared_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            archive = temporary / f"gruut-lang-{language}.tar.gz"
            digest = hashlib.sha256()
            request = urllib.request.Request(
                url, headers={"User-Agent": "NVDA Sonata Sherpa Voices"}
            )
            with network.urlopen(request, timeout=180) as source, open(
                archive, "wb"
            ) as output:
                while True:
                    block = source.read(1024 * 1024)
                    if not block:
                        break
                    digest.update(block)
                    output.write(block)
            if digest.hexdigest().casefold() != expected_hash:
                raise RuntimeError(
                    f"The downloaded {language} pronunciation data failed verification"
                )
            extracted = temporary / "extract"
            extracted.mkdir()
            with tarfile.open(archive, "r:gz") as package:
                base = extracted.resolve()
                for member in package.getmembers():
                    target = (extracted / member.name).resolve()
                    if target != base and base not in target.parents:
                        raise RuntimeError("Unsafe Gruut language archive path")
                package.extractall(extracted)
            candidates = list(extracted.rglob(f"gruut_lang_{language}"))
            source = next(
                (path for path in candidates if (path / "lexicon.db").is_file()),
                None,
            )
            if source is None:
                raise RuntimeError(
                    f"The {language} pronunciation archive is incomplete"
                )
            staging = destination.with_name(destination.name + "-installing")
            if staging.exists():
                shutil.rmtree(staging)
            shutil.copytree(source, staging)
            if destination.exists():
                shutil.rmtree(destination)
            staging.rename(destination)

    def _gruut_ids(self, text):
        ids = []
        language = self.language.replace("_", "-").casefold()
        for sentence in gruut.sentences(str(text), lang=language):
            sentence_phonemes = [
                word.phonemes for word in sentence if word.phonemes
            ]
            if self.is_larynx:
                token_options = {
                    "pad": "_",
                    "blank": "#" if "#" in self.symbols else self.blank,
                }
            else:
                token_options = {
                    "pad": "_",
                    "bos": self.bos if self.use_eos_bos else None,
                    "eos": self.eos if self.use_eos_bos else None,
                    "blank": self.blank if self.add_blank else None,
                    "blank_between": self.blank_between,
                    "blank_at_start": self.blank_at_start,
                    "blank_at_end": self.blank_at_end,
                }
            ids.extend(phonemes2ids.phonemes2ids(
                sentence_phonemes,
                self.symbols,
                **token_options,
                separate={"ˈ", "ˌ", "²"},
                simple_punctuation=True,
            ))
        if not ids:
            raise RuntimeError("Gruut produced no GlowTTS phoneme IDs")
        return np.asarray([ids], dtype=np.int64)

    def _grapheme_ids(self, text):
        tokens = []
        for character in str(text):
            if character in self.symbols:
                tokens.append(character)
                continue
            lowered = character.casefold()
            if lowered in self.symbols:
                tokens.append(lowered)
                continue
            if character.isspace() and self.word_separator:
                if not tokens or tokens[-1] != self.word_separator:
                    tokens.append(self.word_separator)
            elif character.isalnum():
                raise RuntimeError(
                    "GlowTTS received an unsupported grapheme: "
                    + repr(character)
                )
        while tokens and tokens[-1] == self.word_separator:
            tokens.pop()
        if self.add_blank and self.blank:
            expanded = []
            for token in tokens:
                if expanded and "tokens" in self.blank_between:
                    expanded.append(self.blank)
                expanded.append(token)
            tokens = expanded
            if self.blank_at_start:
                tokens.insert(0, self.blank)
            if self.blank_at_end:
                tokens.append(self.blank)
        if self.use_eos_bos:
            if self.bos:
                tokens.insert(0, self.bos)
            if self.eos:
                tokens.append(self.eos)
        if not tokens:
            raise RuntimeError("GlowTTS produced no grapheme IDs")
        return np.asarray(
            [[self.symbols[token] for token in tokens]], dtype=np.int64
        )

    def _phonemize(self, text):
        if self.espeak_dll is None or not self.espeak_dll.is_file():
            raise RuntimeError("NVDA's eSpeak engine is unavailable")
        if (
            self.espeak_data_parent is None
            or not (self.espeak_data_parent / "espeak-ng-data").is_dir()
        ):
            raise RuntimeError("The shared eSpeak language data is unavailable")
        dll_directory = os.add_dll_directory(os.fspath(self.espeak_dll.parent))
        library = ctypes.CDLL(os.fspath(self.espeak_dll))
        library.espeak_Initialize.argtypes = (
            ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
        )
        library.espeak_Initialize.restype = ctypes.c_int
        library.espeak_SetVoiceByName.argtypes = (ctypes.c_char_p,)
        library.espeak_SetVoiceByName.restype = ctypes.c_int
        library.espeak_TextToPhonemes.argtypes = (
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int,
        )
        library.espeak_TextToPhonemes.restype = ctypes.c_char_p
        library.espeak_Terminate.argtypes = ()
        initialized = False
        try:
            if library.espeak_Initialize(
                _AUDIO_OUTPUT_SYNCHRONOUS, 300,
                os.fsencode(self.espeak_data_parent), _INITIALIZE_DONT_EXIT,
            ) <= 0:
                raise RuntimeError("eSpeak phonemizer initialization failed")
            initialized = True
            language = self.language.replace("_", "-").casefold()
            result = library.espeak_SetVoiceByName(language.encode("utf-8"))
            if result and "-" in language:
                result = library.espeak_SetVoiceByName(
                    language.split("-", 1)[0].encode("utf-8")
                )
            if result:
                raise RuntimeError("eSpeak could not select the GlowTTS language")
            encoded = str(text).encode("utf-8") + b"\0"
            storage = ctypes.create_string_buffer(encoded)
            pointer = ctypes.c_void_p(ctypes.addressof(storage))
            parts = []
            while pointer.value:
                value = library.espeak_TextToPhonemes(
                    ctypes.byref(pointer), _CHARS_UTF8, _PHONEMES_IPA,
                )
                if not value:
                    break
                value = value.decode("utf-8")
                if not value:
                    break
                parts.append(value)
            return " ".join(parts).strip()
        finally:
            if initialized:
                library.espeak_Terminate()
            dll_directory.close()

    def _tokenize(self, phonemes):
        # Larynx/Gruut maps contain multi-character affricates and diphthongs.
        # Match the longest declared token, while mapping whitespace to the
        # model's word separator.
        replacements = (
            ("ɜː", "ɚ"), ("ɝ", "ɚ"), ("ɐ", "ə"), ("iːʲ", "i"),
            ("iː", "i"), ("uː", "u"), ("ɹ", "ɹ"), ("ɡ", "ɡ"),
        )
        for source, target in replacements:
            if target in self.symbols:
                phonemes = phonemes.replace(source, target)
        # Length and secondary-articulation marks are absent from many Gruut
        # inventories even when eSpeak emits them for the same base phoneme.
        for mark in ("ː", "ʲ", "ˠ"):
            if mark not in self.symbols:
                phonemes = phonemes.replace(mark, "")
        candidates = sorted(
            (token for token in self.symbols if token not in {self.blank, "|"}),
            key=len, reverse=True,
        )
        tokens = []
        position = 0
        while position < len(phonemes):
            if phonemes[position].isspace():
                while position < len(phonemes) and phonemes[position].isspace():
                    position += 1
                if self.word_separator and tokens and tokens[-1] != self.word_separator:
                    tokens.append(self.word_separator)
                continue
            match = next(
                (token for token in candidates if phonemes.startswith(token, position)),
                None,
            )
            if match is None:
                # eSpeak punctuation and clause markers carry no acoustic value.
                if phonemes[position] in ",.;:!?()[]{}-–—'\"":
                    position += 1
                    continue
                raise RuntimeError(
                    "GlowTTS received an unsupported phoneme: "
                    + repr(phonemes[position])
                )
            tokens.append(match)
            position += len(match)
        while tokens and tokens[-1] == self.word_separator:
            tokens.pop()
        use_blank = bool(self.blank and (self.add_blank or self.is_larynx))
        if use_blank and "tokens" in self.blank_between:
            expanded = []
            for token in tokens:
                if expanded:
                    expanded.append(self.blank)
                expanded.append(token)
            tokens = expanded
        if use_blank and self.blank_at_start:
            tokens.insert(0, self.blank)
        if use_blank and self.blank_at_end:
            tokens.append(self.blank)
        return tokens

    @staticmethod
    def _prepare_mel(mel):
        # Published Larynx GlowTTS normalization.
        mel = np.clip(mel, -1.0, 1.0)
        mel = ((mel + 1.0) * 100.0 / 2.0) - 100.0
        mel = mel + 20.0
        mel = np.power(10.0, mel)
        return np.log(np.clip(mel, 1e-5, None)).astype(np.float32)

    def _prepare_vocoder_input(self, mel):
        mel = np.asarray(mel, dtype=np.float32)
        # Larynx emits signal-normalized mels. Coqui emits log-domain mels,
        # which must not pass through the Larynx conversion.
        if self.is_larynx or float(mel.min()) >= -0.5:
            mel = self._prepare_mel(mel)
        config = self.vocoder_config
        if (
            config.get("stats_norm")
            and config.get("mel_mean") is not None
            and config.get("mel_std") is not None
        ):
            mean = np.asarray(config["mel_mean"], dtype=np.float32).reshape(1, -1, 1)
            std = np.asarray(config["mel_std"], dtype=np.float32).reshape(1, -1, 1)
            mel = (mel - mean) / np.maximum(std, 1e-8)
        return mel.astype(np.float32)

    def generate(self, text, noise_scale=None, length_scale=None):
        if self.use_graphemes:
            ids = self._grapheme_ids(text)
        elif self.use_gruut:
            ids = self._gruut_ids(text)
        else:
            tokens = self._tokenize(self._phonemize(text))
            ids = np.asarray(
                [[self.symbols[token] for token in tokens]], dtype=np.int64
            )
        outputs = self.session.run(None, {
            "input": ids,
            "input_lengths": np.asarray([ids.shape[1]], dtype=np.int64),
            "scales": np.asarray([
                self.default_noise_scale if noise_scale is None else float(noise_scale),
                self.default_length_scale if length_scale is None else float(length_scale),
            ], dtype=np.float32),
        })
        mels = [
            np.asarray(value) for value in outputs
            if np.asarray(value).ndim == 3 and 16 <= np.asarray(value).shape[1] <= 256
        ]
        if not mels:
            raise RuntimeError("GlowTTS returned no mel spectrogram")
        mel = self._prepare_vocoder_input(mels[0])
        input_name = self.vocoder.get_inputs()[0].name
        audio = np.asarray(
            self.vocoder.run(None, {input_name: mel})[0], dtype=np.float32
        ).reshape(-1)
        return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
