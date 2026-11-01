# coding: utf-8
"""FastPitch/SpeedySpeech ONNX inference for Sonata's persistent helper."""

import json
import os
import re
from pathlib import Path

import gruut
import numpy as np
import onnxruntime as ort
import phonemes2ids


class FastPitchEngine:
    _ARABIC_DIGIT_TRANSLATION = str.maketrans(
        "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬",
        "01234567890123456789.,",
    )
    _NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")

    def __init__(self, config_path):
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
        self.language = str(self.config.get("lang") or "en-us")
        self.phoneme_type = str(
            self.config.get("phoneme_type")
            or model_config.get("phoneme_type")
            or "gruut"
        ).casefold()
        self._arabic_diacritizer = None
        self.sample_rate = int(
            self.config.get("sample_rate")
            or (model_config.get("audio") or {}).get("sample_rate")
            or 22050
        )
        # FastPitch's duration predictor cannot process a one-token sequence.
        # Keep two tokens as the engine-wide floor so existing installations
        # gain the fix without requiring their voice configuration to be rebuilt.
        self.minimum_tokens = max(2, int(self.config.get("minimum_tokens") or 0))
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            os.fspath(self.root / self.config.get("model", "model.onnx")),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.inputs = {item.name: item for item in self.session.get_inputs()}
        vocoder_path = (self.root / self.config["vocoder"]).resolve()
        if not vocoder_path.is_file():
            raise RuntimeError("The required FastPitch vocoder is missing")
        self.vocoder = ort.InferenceSession(
            os.fspath(vocoder_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        vocoder_config_path = (
            self.root / self.config.get("vocoder_config", "vocoder.json")
        ).resolve()
        self.vocoder_config = (
            json.loads(vocoder_config_path.read_text(encoding="utf-8"))
            if vocoder_config_path.is_file()
            else {}
        )

    def _phoneme_ids(self, text):
        if self.phoneme_type == "mantoq":
            return self._mantoq_phoneme_ids(text)
        ids = []
        language = self.language.replace("_", "-").casefold()
        for sentence in gruut.sentences(str(text), lang=language):
            sentence_phonemes = [
                word.phonemes for word in sentence if word.phonemes
            ]
            ids.extend(phonemes2ids.phonemes2ids(
                sentence_phonemes,
                self.symbols,
                pad="_",
                bos=None,
                eos=None,
                blank=None,
                blank_between="tokens_and_words",
                blank_at_start=False,
                blank_at_end=False,
                separate={"ˈ", "ˌ", "²"},
                simple_punctuation=True,
            ))
        if not ids:
            raise RuntimeError("Gruut produced no FastPitch phoneme IDs")
        if self.minimum_tokens and len(ids) < self.minimum_tokens:
            ids.extend([int(self.symbols.get("_", 0))] * (self.minimum_tokens - len(ids)))
        return np.asarray([ids], dtype=np.int64)

    def _mantoq_phoneme_ids(self, text):
        """Convert ordinary Arabic text to the model's Buckwalter token IDs."""
        from scriptconv.phonemizers._vendored import mantoq
        from text2tashkeel import Diacritizer

        if self._arabic_diacritizer is None:
            # The bundled Rawi v3 INT8 model restores the vowel marks required
            # by the Halabi/Mantoq phonetic rules. It is small, CPU-only, and
            # stays loaded with the FastPitch model in the persistent helper.
            self._arabic_diacritizer = Diacritizer("rawi-v3-int8")
        text = str(text).translate(self._ARABIC_DIGIT_TRANSLATION)
        text = self._NUMBER_PATTERN.sub(self._arabic_number_word, text)
        vocalized = self._arabic_diacritizer.diacritize(text)
        # Numbers have already been expanded using Sonata's bundled number
        # library. Disabling Mantoq's optional number hook avoids importing the
        # unbundled ovos_number_parser package.
        _normalized, tokens = mantoq.g2p(vocalized, process_numbers=False)
        ids = [
            self.symbols[token]
            for token in tokens
            if token in self.symbols
        ]
        if not ids:
            raise RuntimeError("Mantoq produced no Arabic FastPitch phoneme IDs")
        if self.minimum_tokens and len(ids) < self.minimum_tokens:
            pad_id = int(self.symbols.get("_pad_", 0))
            ids.extend([pad_id] * (self.minimum_tokens - len(ids)))
        return np.asarray([ids], dtype=np.int64)

    @staticmethod
    def _arabic_number_word(match):
        from num2words import num2words

        value_text = match.group(0)
        value = float(value_text) if "." in value_text else int(value_text)
        return num2words(value, lang="ar")

    @staticmethod
    def _integer_input(value, input_info):
        dtype = np.int64 if "int64" in input_info.type else np.int32
        return np.asarray([int(value)], dtype=dtype)

    def _feed(self, token_ids, speaker):
        values = {
            "token_ids": token_ids,
            "pace": np.asarray([1.0], dtype=np.float32),
            "speaker": None,
            "emotion": None,
            "pitch_mul": np.asarray([1.0], dtype=np.float32),
            "pitch_add": np.asarray([0.0], dtype=np.float32),
        }
        if "speaker" in self.inputs:
            values["speaker"] = self._integer_input(speaker, self.inputs["speaker"])
        if "emotion" in self.inputs:
            values["emotion"] = self._integer_input(0, self.inputs["emotion"])
        return {
            name: values[name]
            for name in self.inputs
            if name in values and values[name] is not None
        }

    @staticmethod
    def _periodic_hann(size):
        return 0.5 - 0.5 * np.cos(
            2.0 * np.pi * np.arange(size, dtype=np.float64) / size
        )

    def _vocos_audio(self, outputs):
        magnitude, real, imaginary = (
            np.asarray(value) for value in outputs[:3]
        )
        spectrogram = magnitude * (real + 1j * imaginary)
        n_fft = int(self.vocoder_config.get("n_fft", 1024))
        hop = int(self.vocoder_config.get("hop_length", 256))
        window = self._periodic_hann(n_fft)
        frames = (
            np.fft.irfft(spectrogram, n=n_fft, axis=1)
            * window[None, :, None]
        )
        batch, _, frame_count = frames.shape
        output_size = (frame_count - 1) * hop + n_fft
        audio = np.zeros((batch, output_size), dtype=np.float64)
        envelope = np.zeros_like(audio)
        window_squared = window ** 2
        for frame_index in range(frame_count):
            start = frame_index * hop
            audio[:, start:start + n_fft] += frames[:, :, frame_index]
            envelope[:, start:start + n_fft] += window_squared[None, :]
        audio /= np.maximum(envelope, 1e-11)
        padding = n_fft // 2
        if audio.shape[1] > padding * 2:
            audio = audio[:, padding:-padding]
        return audio.astype(np.float32).reshape(-1)

    def generate(self, text, speaker=0):
        token_ids = self._phoneme_ids(text)
        outputs = self.session.run(None, self._feed(token_ids, speaker))
        mel = next(
            (
                np.asarray(value, dtype=np.float32)
                for value in outputs
                if np.asarray(value).ndim == 3
                and 16 <= np.asarray(value).shape[1] <= 256
            ),
            None,
        )
        if mel is None:
            raise RuntimeError("FastPitch returned no mel spectrogram")
        vocoder_inputs = {item.name: item for item in self.vocoder.get_inputs()}
        vocoder_feed = {}
        if "mel_spec" in vocoder_inputs:
            vocoder_feed["mel_spec"] = mel
        elif "input" in vocoder_inputs:
            vocoder_feed["input"] = mel
        else:
            vocoder_feed[next(iter(vocoder_inputs))] = mel
        if "denoise" in vocoder_inputs:
            vocoder_feed["denoise"] = np.asarray([0.0], dtype=np.float32)
        vocoder_outputs = self.vocoder.run(None, vocoder_feed)
        if len(vocoder_outputs) >= 3:
            audio = self._vocos_audio(vocoder_outputs)
        else:
            audio = np.asarray(vocoder_outputs[0], dtype=np.float32).reshape(-1)
        return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
