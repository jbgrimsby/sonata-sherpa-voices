"""Helper-side bridge for Phoonnx models with non-Sherpa frontends."""
import hashlib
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
        self.zero_nara = None
        self.opentts_uk = None
        self.persian_v2 = None
        self.kale = None
        self.phonon_compact = None
        self.phonon_public = None
        self.pawp = None
        self.kale_tiny = None
        self.ovoz = None
        self.vekol = None
        self.tiny_swara = None
        self.linnet = None
        if self.config.get('pipeline') == 'linnet_native':
            from linnet_engine import LinnetEngine
            self.linnet=LinnetEngine(config_path)
            self.sample_rate=self.linnet.sample_rate
            return
        if self.config.get('pipeline') == 'tiny_swara_onnx':
            from tiny_swara_engine import TinySwaraEngine
            self.tiny_swara=TinySwaraEngine(config_path,espeak_data_parent=espeak_data_parent)
            self.sample_rate=self.tiny_swara.sample_rate
            return
        if self.config.get('pipeline') == 'vekol_onnx':
            from vekol_engine import VekolEngine
            self.vekol=VekolEngine(config_path)
            self.sample_rate=self.vekol.sample_rate
            return
        if self.config.get('pipeline') == 'ovoz_onnx':
            from ovoz_engine import OvozEngine
            self.ovoz=OvozEngine(config_path)
            self.sample_rate=self.ovoz.sample_rate
            return
        if self.config.get('pipeline') == 'kale_tiny_onnx':
            from kale_tiny_engine import KaleTinyEngine
            self.kale_tiny=KaleTinyEngine(config_path)
            self.sample_rate=self.kale_tiny.sample_rate
            return
        if self.config.get('pipeline') == 'pawp_ne_onnx':
            from pawp_engine import PawpEngine
            self.pawp=PawpEngine(config_path)
            self.sample_rate=self.pawp.sample_rate
            return
        if self.config.get('pipeline') == 'phonon_public_native':
            from phonon_public_engine import PhononPublicEngine
            self.phonon_public=PhononPublicEngine(config_path)
            self.sample_rate=self.phonon_public.sample_rate
            return
        if self.config.get('pipeline') == 'phonon_compact_native':
            from phonon_compact_engine import PhononCompactEngine
            self.phonon_compact=PhononCompactEngine(config_path)
            self.sample_rate=self.phonon_compact.sample_rate
            return
        if self.config.get('pipeline') == 'kale_nano_onnx':
            from kale_engine import KaleEngine
            self.kale=KaleEngine(config_path)
            self.sample_rate=self.kale.sample_rate
            return
        if self.config.get('pipeline') == 'pocket_fa_v2_onnx_g2p':
            from persian_v2_engine import PersianV2Engine
            self.persian_v2=PersianV2Engine(config_path)
            self.sample_rate=self.persian_v2.sample_rate
            return
        if self.config.get('pipeline') == 'opentts_uk_onnx':
            from opentts_uk_engine import OpenTtsUkrainianEngine
            self.opentts_uk=OpenTtsUkrainianEngine(config_path)
            self.sample_rate=self.opentts_uk.sample_rate
            return
        if self.config.get('pipeline') == 'zero_nara_onnx':
            from zero_nara_engine import ZeroNaraEngine
            self.zero_nara=ZeroNaraEngine(config_path,espeak_data_parent=espeak_data_parent)
            self.sample_rate=self.zero_nara.sample_rate
            return
        if self.config.get('pipeline') == 'klein_onnx':
            from klein_engine import KleinEngine
            self.klein = KleinEngine(config_path, espeak_data_parent=espeak_data_parent)
            self.sample_rate = self.klein.sample_rate
            return
        if self.config.get('pipeline') == 'erdapfel_apptor_onnx':
            from erdapfel_engine import ErdapfelEngine
            self.apptor = ErdapfelEngine(config_path)
            self.sample_rate = self.apptor.sample_rate
            return
        if self.config.get('pipeline') == 'apptor_at_onnx':
            from apptor_at_engine import ApptorAustrianEngine
            self.apptor = ApptorAustrianEngine(config_path)
            self.sample_rate = self.apptor.sample_rate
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
        model_config = self.root / self.config["model_config"]
        language_override = self.config.get("language")
        if (self.config.get("catalog_id") in ("phoonnx-es-CO-dii-espeak", "phoonnx-es-CO-miro-espeak")
                and language_override == "es_CO" and self.config.get("phoneme_type") == "espeak"
                and self.config.get("alphabet") == "ipa" and model_config.stat().st_size == 2726
                and hashlib.sha256(model_config.read_bytes()).hexdigest() ==
                "27ac1f2a2abf79c9d62811c64085366243abd1237ed60665e08a64acf3626fb5"):
            # es_CO is the NVDA locale. The publisher's config selects the
            # training phonemizer (es-419) for these two original profiles.
            language_override = None
        self.voice = TTSVoice.load(
            model_path=self.root / self.config["model"],
            config_path=model_config,
            lang_code=language_override,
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
        self._hungarian_css10_chunks = None
        if (self.config.get("catalog_id") == "vits-coqui-hu-css10"
                and self.config.get("model_revision") == "edb1c16076789c628cf60d3d734fc07fb6aebf54"):
            from hungarian_css10_frontend import configure, text_chunks
            if configure(self.voice, self.config, self.root / self.config["model_config"]):
                self._hungarian_css10_chunks = text_chunks
        elif (self.config.get("catalog_id") == "vits-coqui-el-cv"
                and self.config.get("model_revision") == "207946a45838cf506ba5aff5bf52a2464e10186a"):
            from greek_coqui_frontend import configure
            configure(self.voice, self.config, self.root / self.config["model_config"])
        self.sample_rate = int(self.voice.config.sample_rate)
        if self.config.get('catalog_id')=='phoonnx-coqui-de-thorsten':
            from coqui_german_frontend import configure
            self._coqui_work_chunks=configure(self.voice,self.config,self.root)
        if self.config.get('catalog_id')=='phoonnx-coqui-en-vctk':
            from coqui_vctk_frontend import configure
            self._coqui_work_chunks=configure(self.voice,self.config,self.root,espeak_data_parent)
        if self.config.get('catalog_id')=='phoonnx-coqui-ca-custom':
            from coqui_catalan_frontend import configure
            self._coqui_work_chunks=configure(self.voice,self.config,self.root,espeak_data_parent)
        if self.config.get('catalog_id')=='phoonnx-coqui-bn-custom-male':
            from coqui_bengali_frontend import configure
            self._coqui_work_chunks=configure(self.voice,self.config,self.root)
        if self.config.get('catalog_id') in ('phoonnx-coqui-uk-mai','phoonnx-coqui-pt-cv',
                'phoonnx-coqui-it-mai-female','phoonnx-coqui-it-mai-male','phoonnx-coqui-ee-openbible',
                'phoonnx-coqui-ha-openbible','phoonnx-coqui-ln-openbible','phoonnx-coqui-yo-openbible',
                'phoonnx-coqui-tw-akuapem-openbible','phoonnx-coqui-tw-asante-openbible'):
            from coqui_work_bounds import configure
            self._coqui_work_chunks = configure(self.config, self.root, self.voice)

    def try_reconfigure_tiny(self,config_path,config=None):
        config=json.loads(Path(config_path).read_text(encoding='utf8')) if config is None else config
        if self.kale_tiny is None or not self.kale_tiny.activate_profile(config_path,config):return False
        self.root=Path(config_path).resolve().parent
        self.config=dict(config)
        return True

    def stream(self, text, cancel_check=None, speaker=None, *, playback_speed=1.0):
        if self.tiny_swara is not None:
            yield from self.tiny_swara.stream(text,cancel_check,speaker=speaker)
            return
        if self.vekol is not None:
            yield from self.vekol.stream(text,cancel_check,speaker=speaker)
            return
        if self.ovoz is not None:
            yield from self.ovoz.stream(text,cancel_check,speaker=speaker)
            return
        if self.kale_tiny is not None:
            yield from self.kale_tiny.stream(text,cancel_check,speaker=speaker)
            return
        if self.pawp is not None:
            yield from self.pawp.stream(text,cancel_check,speaker=speaker)
            return
        if self.phonon_public is not None:
            yield from self.phonon_public.stream(text,cancel_check,speaker=speaker)
            return
        if self.phonon_compact is not None:
            yield from self.phonon_compact.stream(text,cancel_check,speaker=speaker)
            return
        if self.kale is not None:
            yield from self.kale.stream(text,cancel_check,speaker=speaker)
            return
        if self.persian_v2 is not None:
            yield from self.persian_v2.stream(text,cancel_check,speaker=speaker)
            return
        if self.opentts_uk is not None:
            yield from self.opentts_uk.stream(text,cancel_check,speaker=speaker)
            return
        if self.zero_nara is not None:
            yield from self.zero_nara.stream(text,cancel_check,speaker=speaker)
            return
        if self.klein is not None:
            yield from self.klein.stream(text, cancel_check, speaker=speaker)
            return
        if self.linnet is not None:
            yield from self.linnet.stream(text,cancel_check,speaker=speaker)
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
        chunker = (getattr(self, '_coqui_work_chunks', None)
                   or getattr(self, "_hungarian_css10_chunks", None))
        texts = chunker(text) if chunker is not None else (text,)
        for part in texts:
            if chunker is not None and cancel_check and cancel_check():
                return
            if self.config.get('catalog_id')=='phoonnx-coqui-en-vctk':
                from coqui_vctk_frontend import synthesis_config
                audio=self.voice.synthesize(part,syn_config=synthesis_config(self.config,speaker))
            elif self.config.get('catalog_id')=='phoonnx-coqui-ca-custom':
                from coqui_catalan_frontend import synthesis_config
                audio=self.voice.synthesize(part,syn_config=synthesis_config(self.config,speaker))
            else:
                audio=self.voice.synthesize(part)
            for chunk in audio:
                if cancel_check and cancel_check():
                    return
                pcm = getattr(chunk, "audio_int16_bytes", None)
                if pcm is None:
                    audio = np.asarray(chunk.audio, dtype=np.float32).reshape(-1)
                    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
                if pcm:
                    yield pcm

    def close(self):
        if self.phonon_public is not None:
            self.phonon_public.close()
            self.phonon_public=None
        if self.tiny_swara is not None:
            self.tiny_swara.close()
            self.tiny_swara=None
        if self.vekol is not None:
            self.vekol.close()
            self.vekol=None
        if self.ovoz is not None:
            self.ovoz.close()
            self.ovoz=None
        if self.kale_tiny is not None:
            self.kale_tiny.close()
            self.kale_tiny=None
        if self.pawp is not None:
            self.pawp.close()
            self.pawp=None
        if self.phonon_compact is not None:
            self.phonon_compact.close()
            self.phonon_compact=None
        if self.kale is not None:
            self.kale.close()
            self.kale=None
        if self.persian_v2 is not None:
            self.persian_v2.close()
            self.persian_v2=None
        if self.linnet is not None:
            self.linnet.close()
            self.linnet=None
        if self.opentts_uk is not None:
            self.opentts_uk.close()
            self.opentts_uk=None
        if self.zero_nara is not None:
            self.zero_nara.close()
            self.zero_nara=None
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
        if self.config.get('catalog_id')in ('phoonnx-coqui-en-vctk','phoonnx-coqui-ca-custom')and getattr(self,'voice',None)is not None:
            release=getattr(self.voice.phonemizer,'close',None)
            if release is not None:release()
        self.voice = None
