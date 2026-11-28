"""Helper-side bridge for Phoonnx models with non-Sherpa frontends."""
import json
import os
import sys
from pathlib import Path

import numpy as np


class PhoonnxEngine:
    def __init__(self, config_path, espeak_data_parent=None):
        self.root = Path(config_path).parent
        self.config = json.loads(Path(config_path).read_text(encoding="utf-8"))
        self.hebrew = None
        self.piper = None
        self.vaniq = None
        self.supra = None
        self.paradis = None
        self.steer = None
        self.aurora = None
        self.phonon = None
        self.noa = None
        self.vifasttts = None
        self.ema_lightning = None
        self.leokani = None
        self.ninada = None
        self.kokoro_streaming = None
        self.kitten2 = None
        self.inflect = None
        self.junco = None
        self.tiny_voca = None
        self.kitsune = None
        self.klein = None
        self.apptor = None
        if self.config.get('pipeline') == 'klein_onnx':
            from klein_engine import KleinEngine
            self.klein = KleinEngine(config_path, espeak_data_parent=espeak_data_parent)
            self.sample_rate = self.klein.sample_rate
            return
        if self.config.get('pipeline') == 'apptor_onnx':
            from apptor_engine import ApptorEngine
            self.apptor = ApptorEngine(config_path)
            self.sample_rate = self.apptor.sample_rate
            return
        if self.config.get('pipeline') == 'kitsune_onnx':
            from kitsune_engine import KitsuneEngine
            self.kitsune = KitsuneEngine(config_path, espeak_data_parent=espeak_data_parent)
            self.sample_rate = self.kitsune.sample_rate
            return
        if self.config.get('pipeline') == 'tiny_voca_onnx':
            from tiny_voca_engine import TinyVocaEngine
            self.tiny_voca = TinyVocaEngine(config_path)
            self.sample_rate = self.tiny_voca.sample_rate
            return
        if self.config.get('pipeline') == 'junco_onnx':
            from junco_engine import JuncoEngine
            self.junco = JuncoEngine(config_path, espeak_data_parent=espeak_data_parent)
            self.sample_rate = self.junco.sample_rate
            return
        if self.config.get('pipeline') == 'inflect_v3_onnx':
            from inflect_engine import InflectEngine
            self.inflect = InflectEngine(config_path)
            self.sample_rate = self.inflect.sample_rate
            return
        if self.config.get('pipeline') == 'kitten2_onnx':
            from kitten2_engine import Kitten2Engine
            self.kitten2=Kitten2Engine(config_path,espeak_data_parent=espeak_data_parent)
            self.sample_rate=self.kitten2.sample_rate
            return
        if self.config.get("pipeline") == "ninada_onnx":
            from ninada_engine import NinadaEngine
            self.ninada = NinadaEngine(config_path)
            self.sample_rate = self.ninada.sample_rate
            return
        if self.config.get("pipeline") == "kokoro_streaming":
            from kokoro_streaming_engine import KokoroStreamingEngine
            self.kokoro_streaming = KokoroStreamingEngine(config_path)
            self.sample_rate = self.kokoro_streaming.sample_rate
            return
        if self.config.get("pipeline") == "leokani_onnx":
            from leokani_engine import LeokaniEngine
            self.leokani = LeokaniEngine(config_path, espeak_data_parent=espeak_data_parent)
            self.sample_rate = self.leokani.sample_rate
            return
        if self.config.get("pipeline") == "ema_lightning_onnx":
            from ema_lightning_engine import EmaLightningEngine
            self.ema_lightning = EmaLightningEngine(config_path)
            self.sample_rate = self.ema_lightning.sample_rate
            return
        if self.config.get("pipeline") == "vifasttts_onnx":
            from vifasttts_engine import ViFastTtsEngine
            self.vifasttts = ViFastTtsEngine(config_path)
            self.sample_rate = self.vifasttts.sample_rate
            return
        if self.config.get("pipeline") == "piper_renikud":
            from piper_renikud_engine import NoaPiperEngine
            self.noa = NoaPiperEngine(config_path)
            self.sample_rate = self.noa.sample_rate
            return
        if self.config.get("pipeline") == "phonon_native":
            from phonon_engine import PhononEngine
            self.phonon = PhononEngine(config_path)
            self.sample_rate = self.phonon.sample_rate
            return
        if self.config.get("pipeline") == "aurora_onnx":
            from aurora_engine import AuroraEngine
            self.aurora = AuroraEngine(config_path)
            self.sample_rate = self.aurora.sample_rate
            return
        if self.config.get("pipeline") == "steer_native":
            from steer_engine import SteerEngine
            self.steer = SteerEngine(config_path)
            self.sample_rate = self.steer.sample_rate
            return
        if self.config.get("pipeline") == "paradis_onnx":
            from paradis_engine import ParadisEngine
            self.paradis = ParadisEngine(config_path, espeak_data_parent=espeak_data_parent)
            self.sample_rate = self.paradis.sample_rate
            return
        if self.config.get("pipeline") == "supra_onnx":
            from supra_engine import SupraEngine
            self.supra = SupraEngine(config_path)
            self.sample_rate = self.supra.sample_rate
            return
        if self.config.get("pipeline") == "vaniq_vits":
            from vaniq_engine import VaniqEngine
            self.vaniq = VaniqEngine(config_path, espeak_data_parent=espeak_data_parent)
            self.sample_rate = self.vaniq.sample_rate
            return
        if self.config.get("pipeline") == "piper_native":
            from piper_frontend_engine import PiperFrontendEngine
            self.piper = PiperFrontendEngine(config_path, espeak_data_parent=espeak_data_parent)
            self.sample_rate = self.piper.sample_rate
            return
        if self.config.get("pipeline") == "piper_hebrew":
            from piper_hebrew_engine import HebrewPiperEngine
            self.hebrew = HebrewPiperEngine(config_path)
            self.sample_rate = self.hebrew.sample_rate
            return
        runtime = Path(__file__).resolve().parents[2] / "libs" / "phoonnx_runtime"
        if os.fspath(runtime) not in sys.path:
            sys.path.insert(0, os.fspath(runtime))
        from phoonnx.voice import TTSVoice
        from phoonnx.config import get_phonemizer
        engine_params = {}
        if self.config.get("style"):
            engine_params["style_path"] = os.fspath(self.root / self.config["style"])
        self.voice = TTSVoice.load(
            model_path=self.root / self.config["model"],
            config_path=self.root / self.config["model_config"],
            lang_code=self.config.get("language"),
            phoneme_type_str=self.config.get("phoneme_type"),
            alphabet_str=self.config.get("alphabet"),
            engine_params=engine_params or None,
            providers=["CPUExecutionProvider"],
        )
        frontend = self.config.get("stress_model") or self.config.get("dictionary")
        if frontend:
            frontend = os.fspath(self.root / frontend)
            self.voice.config.phonemizer_model = frontend
            self.voice.phonemizer = get_phonemizer(
                self.voice.config.phoneme_type,
                alphabet=self.voice.config.alphabet,
                model=frontend,
            )
        self.sample_rate = int(self.voice.config.sample_rate)

    def stream(self, text, cancel_check=None, speaker=None, *, playback_speed=1.0):
        if self.klein is not None:
            yield from self.klein.stream(text, cancel_check, speaker=speaker)
            return
        if self.apptor is not None:
            yield from self.apptor.stream(text, cancel_check, speaker=speaker)
            return
        if self.kitsune is not None:
            yield from self.kitsune.stream(text, cancel_check, speaker=speaker)
            return
        if self.tiny_voca is not None:
            yield from self.tiny_voca.stream(text, cancel_check, speaker=speaker)
            return
        if self.junco is not None:
            yield from self.junco.stream(text, cancel_check, speaker=speaker)
            return
        if self.inflect is not None:
            yield from self.inflect.stream(text, cancel_check, speaker=speaker)
            return
        if self.kitten2 is not None:
            yield from self.kitten2.stream(text,cancel_check,speaker=speaker)
            return
        if self.ninada is not None:
            yield from self.ninada.stream(text, cancel_check, speaker=speaker)
            return
        if self.kokoro_streaming is not None:
            yield from self.kokoro_streaming.stream(text, cancel_check, speaker=speaker, playback_speed=playback_speed)
            return
        if self.leokani is not None:
            yield from self.leokani.stream(text, cancel_check, speaker=speaker)
            return
        if self.ema_lightning is not None:
            yield from self.ema_lightning.stream(text, cancel_check, speaker=speaker)
            return
        if self.vifasttts is not None:
            yield from self.vifasttts.stream(text, cancel_check, speaker=speaker)
            return
        if self.noa is not None:
            yield from self.noa.stream(text, cancel_check, speaker=speaker)
            return
        if self.phonon is not None:
            yield from self.phonon.stream(text, cancel_check, speaker=speaker)
            return
        if self.aurora is not None:
            yield from self.aurora.stream(text, cancel_check, speaker=speaker)
            return
        if self.steer is not None:
            yield from self.steer.stream(text, cancel_check, speaker=speaker)
            return
        if self.paradis is not None:
            yield from self.paradis.stream(text, cancel_check, speaker=speaker)
            return
        if self.supra is not None:
            yield from self.supra.stream(text, cancel_check, speaker=speaker)
            return
        if self.vaniq is not None:
            yield from self.vaniq.stream(text, cancel_check, speaker=speaker)
            return
        if self.piper is not None:
            yield from self.piper.stream(text, cancel_check, speaker=speaker)
            return
        if self.hebrew is not None:
            yield from self.hebrew.stream(text, cancel_check)
            return
        # Several Unicode-fronted Phoonnx voices publish only lowercase symbols.
        # Apply this only when the catalog explicitly marks that model; doing it
        # globally would incorrectly alter frontends which preserve case.
        if self.config.get("lowercase_text"):
            text = text.lower()
        for chunk in self.voice.synthesize(text):
            if cancel_check and cancel_check():
                return
            pcm = getattr(chunk, "audio_int16_bytes", None)
            if pcm is None:
                audio = np.asarray(chunk.audio, dtype=np.float32).reshape(-1)
                pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
            if pcm:
                yield pcm

    def close(self):
        if self.klein is not None:
            self.klein.close()
            self.klein = None
        if self.apptor is not None:
            self.apptor.close()
            self.apptor = None
        if self.kitsune is not None:
            self.kitsune.close()
            self.kitsune = None
        if self.tiny_voca is not None:
            self.tiny_voca.close()
            self.tiny_voca = None
        if self.junco is not None:
            self.junco.close()
            self.junco = None
        if self.inflect is not None:
            self.inflect.close()
            self.inflect = None
        if self.kitten2 is not None:
            self.kitten2.close()
            self.kitten2=None
        if self.ninada is not None:
            self.ninada.close()
            self.ninada = None
        if self.kokoro_streaming is not None:
            self.kokoro_streaming.close()
            self.kokoro_streaming = None
        if self.leokani is not None:
            self.leokani.close()
            self.leokani = None
        if self.ema_lightning is not None:
            self.ema_lightning.close()
            self.ema_lightning = None
        if self.vifasttts is not None:
            self.vifasttts.close()
            self.vifasttts = None
        if self.noa is not None:
            self.noa.close()
            self.noa = None
        if self.phonon is not None:
            self.phonon.close()
            self.phonon = None
        if self.aurora is not None:
            self.aurora.close()
            self.aurora = None
        if self.steer is not None:
            self.steer.close()
            self.steer = None
        if self.paradis is not None:
            self.paradis.close()
            self.paradis = None
        if self.supra is not None:
            self.supra.close()
            self.supra = None
        if self.vaniq is not None:
            self.vaniq.close()
            self.vaniq = None
        if self.piper is not None:
            self.piper.close()
            self.piper = None
        if self.hebrew is not None:
            self.hebrew.close()
            self.hebrew = None
        self.voice = None
