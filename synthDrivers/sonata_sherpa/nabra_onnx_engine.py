# coding: utf-8

"""ONNX inference and Arabic text preparation for Nabra models."""

import ctypes
import json
import os
import re
import zipfile
from pathlib import Path

import numpy as np
import onnxruntime as ort


_AUDIO_OUTPUT_SYNCHRONOUS = 2
_INITIALIZE_DONT_EXIT = 0x8000
_CHARS_UTF8 = 1
_IPA = 2
_SEPARATOR = ord("|") << 8
_SYLLABLE_DOT = re.compile(r"(?<=\S)\.(?=\S)")
_CITATION = re.compile(r"\[[^\]]*\]")
_LATIN_RUN = re.compile(r"[A-Za-z]+")


class NabraOnnxEngine:
    def __init__(self, config_path, espeak_dll, espeak_data_parent):
        self.voice_path = Path(config_path).resolve()
        config = json.loads(self.voice_path.read_text(encoding="utf-8"))
        self.sample_rate = int(config.get("sample_rate") or 24000)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(
            os.fspath(self.voice_path.parent / config.get("model", "model.onnx")),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        metadata = self.session.get_modelmeta().custom_metadata_map
        model_config = json.loads(metadata.get("kokoro_config") or "{}")
        vocab = model_config.get("vocab", {})
        vocab_path = self.voice_path.parent / config.get(
            "vocab", config.get("tokens", "vocab.json")
        )
        if not vocab and vocab_path.is_file():
            if vocab_path.suffix.casefold() == ".json":
                vocab_data = json.loads(vocab_path.read_text(encoding="utf-8"))
                # Official distilled Nabra exports keep the vocabulary inside
                # config.json; older 82M packages use a flat vocab.json.
                vocab = vocab_data.get("vocab", vocab_data)
            else:
                vocab = self._load_tokens(vocab_path)
        self.vocab = {str(key): int(value) for key, value in vocab.items()}
        if not self.vocab:
            raise RuntimeError("The Nabra model has no usable vocabulary")
        # Nabra trains Arabic ayn and hah in two otherwise unused Kokoro
        # vocabulary slots.  The original 82M vocab.json names them, while the
        # official 7M config expects frontends to add them explicitly.
        self.vocab.setdefault("ʕ", 7)
        self.vocab.setdefault("ħ", 8)
        self.voice = self._load_voice(self.voice_path.parent / config.get("voice", "voices_af_msa.pt"))
        input_names = {item.name for item in self.session.get_inputs()}
        self._style_input = "ref_s" if "ref_s" in input_names else "style"
        self._diacritizer = None

        self._dll_directory = os.add_dll_directory(os.fspath(Path(espeak_dll).parent))
        self._espeak = ctypes.CDLL(os.fspath(espeak_dll))
        self._espeak.espeak_Initialize.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int)
        self._espeak.espeak_Initialize.restype = ctypes.c_int
        self._espeak.espeak_SetVoiceByName.argtypes = (ctypes.c_char_p,)
        self._espeak.espeak_SetVoiceByName.restype = ctypes.c_int
        self._espeak.espeak_TextToPhonemes.argtypes = (
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int
        )
        self._espeak.espeak_TextToPhonemes.restype = ctypes.c_char_p
        self._espeak.espeak_Terminate.argtypes = ()
        self._espeak.espeak_Terminate.restype = ctypes.c_int
        rate = self._espeak.espeak_Initialize(
            _AUDIO_OUTPUT_SYNCHRONOUS,
            300,
            os.fsencode(espeak_data_parent),
            _INITIALIZE_DONT_EXIT,
        )
        if rate <= 0:
            raise RuntimeError(f"eSpeak initialization failed with code {rate}")
        if self._espeak.espeak_SetVoiceByName(b"ar") != 0:
            raise RuntimeError("eSpeak has no Arabic voice")

    @staticmethod
    def _load_voice(path):
        path = Path(path)
        if path.suffix.casefold() == ".npy":
            return np.load(path)
        if path.suffix.casefold() == ".bin":
            values = np.fromfile(path, dtype="<f4")
            if values.size < 510 * 256 or values.size % 256:
                raise RuntimeError("The Nabra speaker pack has an unexpected size")
            return values.reshape((-1, 1, 256))
        # torch.save stores this plain float32 tensor in a ZIP container.  Read
        # its storage directly so the installed voice never needs PyTorch.
        with zipfile.ZipFile(path) as archive:
            storage_names = [name for name in archive.namelist() if "/data/" in name]
            if len(storage_names) != 1:
                raise RuntimeError("The Nabra speaker pack has an unexpected layout")
            values = np.frombuffer(archive.read(storage_names[0]), dtype="<f4").copy()
        if values.size < 510 * 256 or values.size % 256:
            raise RuntimeError("The Nabra speaker pack has an unexpected size")
        return values.reshape((-1, 1, 256))

    @staticmethod
    def _load_tokens(path):
        vocab = {}
        for raw_line in Path(path).read_text(encoding="utf-8").splitlines():
            token, separator, value = raw_line.rpartition(" ")
            if not separator:
                continue
            try:
                vocab[token] = int(value)
            except ValueError:
                continue
        return vocab

    def close(self):
        espeak = getattr(self, "_espeak", None)
        if espeak is not None:
            try:
                espeak.espeak_Terminate()
            finally:
                self._espeak = None
        directory = getattr(self, "_dll_directory", None)
        if directory is not None:
            directory.close()
            self._dll_directory = None

    def _vocalize(self, text):
        from text2tashkeel import Diacritizer

        if self._diacritizer is None:
            self._diacritizer = Diacritizer("rawi-v3-int8")
        text = _CITATION.sub(" ", str(text))
        text = _LATIN_RUN.sub(" ", text)
        return self._diacritizer.diacritize(" ".join(text.split()))

    def _phonemize(self, text):
        encoded = self._vocalize(text).encode("utf-8", errors="ignore") + b"\0"
        buffer = ctypes.create_string_buffer(encoded)
        pointer = ctypes.c_void_p(ctypes.addressof(buffer))
        parts = []
        while pointer.value:
            result = self._espeak.espeak_TextToPhonemes(
                ctypes.byref(pointer), _CHARS_UTF8, _IPA | _SEPARATOR
            )
            if not result:
                break
            parts.append(result.decode("utf-8").replace("|", ""))
        phonemes = " ".join(part.strip() for part in parts if part.strip())
        phonemes = _SYLLABLE_DOT.sub("", phonemes)
        for marker in ("̪", "ˤ", "[", "]", "{", "}"):
            phonemes = phonemes.replace(marker, "")
        return phonemes

    def generate(self, text):
        phonemes = self._phonemize(text)
        ids = [self.vocab[ch] for ch in phonemes if ch in self.vocab]
        if not ids:
            return b""
        if len(ids) > 510:
            ids = ids[:510]
        token_ids = np.asarray([[0, *ids, 0]], dtype=np.int64)
        style = np.asarray(self.voice[len(ids) - 1], dtype=np.float32)
        audio = self.session.run(None, {
            "input_ids": token_ids,
            self._style_input: style,
            "speed": np.asarray([1.0], dtype=np.float32),
        })[0]
        audio = np.clip(np.asarray(audio).reshape(-1).astype(np.float32), -1.0, 1.0)
        return (audio * 32767.0).astype("<i2").tobytes()
