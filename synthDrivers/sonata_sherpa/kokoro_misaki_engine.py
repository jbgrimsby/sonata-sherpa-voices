# coding: utf-8
"""Native Misaki phonemization plus direct ONNX inference for distilled Kokoro."""
import ctypes
import json
import os
from pathlib import Path
import threading
import unicodedata
import weakref

import numpy as np
import onnxruntime as ort

_SHARED_MODELS=weakref.WeakValueDictionary()
_SHARED_LOCK=threading.RLock()


class _SharedModel:
    def __init__(self,path,options):
        self.session=ort.InferenceSession(os.fspath(path),sess_options=options,providers=['CPUExecutionProvider'])


def _model(root,config,options):
    path=(root/config.get('model','model.onnx')).resolve()
    if not config.get('paradee_language'):
        return _SharedModel(path,options)
    key=(os.path.normcase(str(path)),str(config.get('model_revision','')))
    with _SHARED_LOCK:
        model=_SHARED_MODELS.get(key)
        if model is None:
            model=_SharedModel(path,options)
            _SHARED_MODELS[key]=model
        return model


class KokoroMisakiEngine:
    def __init__(self, config_path, espeak_dll=None, espeak_data_parent=None):
        self.config_path = Path(config_path).resolve()
        root = self.config_path.parent
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self._mesm_gain_db=None
        if config.get('mesm_key') is not None:
            from sonata_mesm_tts import level
            self._mesm_gain_db=level(config)
        self._strict_tokens=bool(config.get('paradee_language'))
        self.sample_rate = int(config.get("sample_rate") or 24000)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self._shared_model=_model(root,config,options)
        self.session=self._shared_model.session
        self._ipa_frontends={}
        self._espeak_dll,self._espeak_data_parent=espeak_dll,espeak_data_parent
        metadata = self.session.get_modelmeta().custom_metadata_map
        model_config = json.loads(metadata.get("kokoro_config") or "{}")
        vocab = model_config.get("vocab") or self._load_tokens(root / config.get("tokens", "tokens.txt"))
        self.vocab = {str(key): int(value) for key, value in vocab.items()}
        if not self.vocab:
            raise RuntimeError("The Kokoro model has no usable vocabulary")
        # Paradee embeds its voice(s); older 7M Kokoro requires an external style
        # pack. Keep all three contracts explicit for old installed profiles.
        self.fixed_voice = bool(config.get("fixed_voice", False))
        self.voice_input = bool(config.get("voice_input", False))
        self.speakers = {int(k): str(v) for k, v in config.get(
            "speakers", {"0": config.get("speaker_name", "Default speaker")}).items()}
        self.speaker_accents = {int(k): str(v) for k, v in config.get(
            "speaker_accents", {str(k): "us" for k in self.speakers}).items()}
        self.speaker_languages={int(k):str(v) for k,v in config.get('speaker_languages',
            {str(k):'en-'+accent for k,accent in self.speaker_accents.items()}).items()}
        if (not self.speakers or set(self.speaker_languages)!=set(self.speakers)
                or any(v not in {'en-us','en-gb','hi','fr-fr','es'} for v in self.speaker_languages.values())):
            raise ValueError("The Kokoro speaker/phonemizer configuration is invalid")
        if self.voice_input:
            count=int(config.get('model_voice_count',len(self.speakers)))
            if (not 1<=count<=256 or not self.fixed_voice or not set(self.speakers)<=set(range(count))
                    or (not config.get('paradee_language') and set(self.speakers)!=set(range(len(self.speakers))))):
                raise ValueError("Embedded Kokoro voices require consecutive speaker IDs")
            inputs = {value.name: value for value in self.session.get_inputs()}
            if (set(inputs) != {"input_ids", "speed", "voice"}
                    or inputs["voice"].type != "tensor(int64)" or inputs["voice"].shape != [1]):
                raise ValueError("The Kokoro graph does not match its voice-input profile")
        elif set(self.speakers) != {0}:
            raise ValueError("This Kokoro graph has only one configured speaker")
        self.voice = None if self.fixed_voice else self._load_voice(root / config.get("voices", "voices.bin"))
        self._phonemizer=self._british=None
        if not any(lang.startswith('en-') for lang in self.speaker_languages.values()):
            return
        phonemizer = root / config.get("phonemizer", "sonata-misaki.dll")
        if not phonemizer.is_file():
            phonemizer = Path(__file__).with_name("sonata-misaki.dll")
        self._phonemizer = ctypes.CDLL(os.fspath(phonemizer))
        self._phonemizer.SonataMisakiPhonemizeUtf8.argtypes = [ctypes.c_char_p]
        self._phonemizer.SonataMisakiPhonemizeUtf8.restype = ctypes.c_void_p
        self._phonemizer.SonataMisakiFree.argtypes = [ctypes.c_void_p]
        self._phonemizer.SonataMisakiFree.restype = None
        self._british = None
        if "en-gb" in self.speaker_languages.values():
            try:
                self._british = self._phonemizer.SonataMisakiPhonemizeBritishUtf8
            except AttributeError as error:
                raise RuntimeError("The native frontend needs British English support") from error
            self._british.argtypes = [ctypes.c_char_p]
            self._british.restype = ctypes.c_void_p

    @staticmethod
    def _load_tokens(path):
        result = {}
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            token, separator, value = line.rpartition(" ")
            if separator:
                try:
                    result[token] = int(value)
                except ValueError:
                    pass
        return result

    @staticmethod
    def _load_voice(path):
        values = np.fromfile(path, dtype="<f4")
        if values.size < 510 * 256 or values.size % 256:
            raise RuntimeError("The Kokoro speaker pack has an unexpected size")
        return values.reshape((-1, 1, 256))

    def close(self):
        for frontend in self._ipa_frontends.values():frontend.close()
        self._ipa_frontends.clear()
        self.session = None
        self._shared_model=None
        self._phonemizer = None
        self._british = None

    def phonemize(self, text, *, british=False):
        frontend = self._british if british else self._phonemizer.SonataMisakiPhonemizeUtf8
        if frontend is None:
            raise RuntimeError("British English phonemization is not configured")
        pointer = frontend(str(text).encode("utf-8"))
        if not pointer:
            raise RuntimeError("The native Misaki frontend failed")
        try:
            return ctypes.string_at(pointer).decode("utf-8")
        finally:
            self._phonemizer.SonataMisakiFree(pointer)

    def generate(self, text, speed=1.0, speaker=0):
        if speaker not in self.speakers:
            raise ValueError("The requested Kokoro speaker is unavailable")
        language=self.speaker_languages[speaker]
        if language.startswith('en-'):
            phonemes=self.phonemize(text,british=True) if language=='en-gb' else self.phonemize(text)
        else:
            from ipa_frontend import IPAFrontend
            if language not in self._ipa_frontends:
                self._ipa_frontends[language]=IPAFrontend(self._espeak_dll,self._espeak_data_parent,language,kokoro=True)
            phonemes=self._ipa_frontends[language](text)
            unknown=set(phonemes)-set(self.vocab)
            if any(unicodedata.category(ch)[0] not in 'PZS' for ch in unknown):
                raise ValueError('The Paradee frontend produced unsupported phonemes')
        ids = [self.vocab[ch] for ch in phonemes if ch in self.vocab]
        if not ids:
            return b""
        if self._strict_tokens and len(ids)>510:
            raise ValueError('The Kokoro phoneme budget was exceeded')
        ids=ids[:510]
        inputs = {
            "input_ids": np.asarray([[0, *ids, 0]], dtype=np.int64),
            "speed": np.asarray([float(speed)], dtype=np.float32),
        }
        if not self.fixed_voice:
            inputs["style"] = np.asarray(self.voice[len(ids) - 1], dtype=np.float32)
        if self.voice_input:
            inputs["voice"] = np.asarray([speaker], dtype=np.int64)
        audio = self.session.run(None, inputs)[0]
        if not np.isfinite(audio).all():raise ValueError('The Kokoro model returned nonfinite audio')
        audio = np.asarray(audio).reshape(-1).astype(np.float32)
        if self._mesm_gain_db is not None:
            # Publisher's per-voice level and soft knee. This is Mesm-only,
            # leaves all samples/timing intact and precedes NVDA volume/Sonic.
            audio=audio*np.float32(10**(self._mesm_gain_db/20))
            magnitude=np.abs(audio)
            audio=np.where(magnitude<=.9,audio,np.sign(audio)*(.9+.1*np.tanh((magnitude-.9)/.1))).astype(np.float32)
        else:
            audio=np.clip(audio,-1.,1.)
        return (audio * 32767.0).astype("<i2").tobytes()
