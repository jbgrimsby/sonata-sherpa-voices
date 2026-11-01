"""ViFastTts Vietnamese through the existing serialized helper and native ORT.

GPL-3.0-or-later adapter; MIT frontend/DSP provenance in _vifasttts/NOTICE.txt.
No model weights, Torch, user-working-directory imports or network activity.
"""
import json
from pathlib import Path
import re
import threading

import numpy as np
import onnxruntime as ort

from _vifasttts.frontend.normalizer import NormalizerOptions
from _vifasttts.frontend.pipeline import parse_text
from _vifasttts.frontend.vocab import ComponentVocabs, VOCAB_HASH, VOCAB_VERSION
from _vifasttts.runtime.istft import istft
from _vifasttts.runtime.postprocess import postprocess, sharpen_mel_numpy
from piper_hebrew_engine import _session_options, text_chunks
from text_boundaries import TextBoundaryError
from vifasttts_profile import verify


class ViFastTtsEngine:
    sample_rate = 24000

    def __init__(self, config_path):
        self.acoustic = self.vocoder = None
        path = Path(config_path).resolve()
        config = json.loads(path.read_text(encoding="utf-8"))
        if config.get("pipeline") != "vifasttts_onnx":
            raise ValueError("ViFastTts requires its explicit pipeline")
        verify(path.parent, config.get("catalog_id") or config.get("id") or "vifasttts-ngochuyen-small-vi")
        builtin = json.loads((Path(__file__).with_name("_vifasttts") / "overrides_tech_vi.json").read_text(encoding="utf-8"))
        phrases = {k: v for k, v in builtin.items() if not re.fullmatch(r"[A-Za-zÀ-ỹĐđ]+", k)}
        self.options = NormalizerOptions(dialect="north", exact_overrides=phrases, english_overrides=builtin)
        self.vocabs = ComponentVocabs.default()
        try:
            self.acoustic = ort.InferenceSession(str(path.parent / "acoustic.onnx"), _session_options(), providers=["CPUExecutionProvider"])
            self.vocoder = ort.InferenceSession(str(path.parent / "vocoder.onnx"), _session_options(), providers=["CPUExecutionProvider"])
            acoustic_meta = self.acoustic.get_modelmeta().custom_metadata_map
            vocoder_meta = self.vocoder.get_modelmeta().custom_metadata_map
            if (acoustic_meta.get("vocab_hash") != VOCAB_HASH or acoustic_meta.get("vocab_version") != VOCAB_VERSION
                    or acoustic_meta.get("arch") != "v2_slot5"
                    or acoustic_meta.get("mel_hash") != vocoder_meta.get("mel_hash")
                    or acoustic_meta.get("stats_sha256") != vocoder_meta.get("stats_sha256")
                    or vocoder_meta.get("sample_rate") != "24000"
                    or vocoder_meta.get("n_fft") != "1024" or vocoder_meta.get("hop_length") != "256"):
                raise ValueError("ViFastTts graph/frontend metadata mismatch")
            self.inputs = [i.name for i in self.acoustic.get_inputs()]
            self.outputs = [i.name for i in self.acoustic.get_outputs()]
            if self.inputs not in (["features", "speed"], ["features", "speed", "gate_threshold"]):
                raise ValueError("Unexpected ViFastTts acoustic inputs")
            if [i.name for i in self.vocoder.get_inputs()] != ["mel"]:
                raise ValueError("Unexpected ViFastTts vocoder input")
        except BaseException:
            self.close()
            raise

    def _run(self, session, feeds, cancelled):
        if cancelled():
            return None
        options = ort.RunOptions()
        finished = threading.Event()
        def watch():
            while not finished.wait(.01):
                if cancelled():
                    options.terminate = True
                    return
        thread = threading.Thread(target=watch, daemon=True, name="ViFastTtsCancel")
        thread.start()
        try:
            try:
                result = session.run(None, feeds, options)
            except Exception:
                if cancelled():
                    return None
                raise
            if cancelled():
                return None
            if not all(np.isfinite(value).all() for value in result):
                raise ValueError("Nonfinite ViFastTts graph output")
            return result
        finally:
            finished.set()
            thread.join()

    def _plan(self, text, cancelled):
        # Root speech normalization runs first. The model's matching Vietnamese
        # syllable frontend remains necessary; never substitute generic eSpeak IDs.
        plan = []
        for chunk in text_chunks(text, cancel_check=cancelled):
            if cancelled():
                return []
            items = parse_text(chunk, options=self.options, resolve_oov=True)
            if any(item.status.value != "VALID" for item in items):
                # Reuse the helper/client's typed lexical-admission recovery.
                # _plan validates the complete request before any native PCM,
                # so its existing playback-turn eSpeak fallback cannot repeat
                # a spoken prefix or bypass cancellation/index/lookahead rules.
                raise TextBoundaryError("ViFastTts needs fallback for an unsupported token")
            if len(items) > 256:
                raise TextBoundaryError("ViFastTts syllable budget exceeded")
            if items:
                plan.append(np.asarray([[self.vocabs.encode(item) for item in items]], dtype=np.int64))
        return plan

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError("ViFastTts has one fixed voice")
        cancelled = cancel_check or (lambda: False)
        for features in self._plan(text, cancelled):
            feeds = {self.inputs[0]: features, self.inputs[1]: np.asarray([1.], np.float32)}
            if len(self.inputs) == 3:
                feeds[self.inputs[2]] = np.asarray([.5], np.float32)
            values = self._run(self.acoustic, feeds, cancelled)
            if values is None:
                return
            mel = dict(zip(self.outputs, values))["mel"]
            if mel.ndim != 3 or mel.shape[0] != 1 or not 1 <= mel.shape[1] <= 4096 or mel.shape[2] != 100:
                raise ValueError("Invalid ViFastTts mel shape/duration")
            values = self._run(self.vocoder, {"mel": sharpen_mel_numpy(mel, 1.5)}, cancelled)
            if values is None:
                return
            if len(values) != 2 or values[0].shape != values[1].shape or values[0].shape[:2] != (1, 513):
                raise ValueError("Invalid ViFastTts spectrum shape")
            audio = postprocess(istft(values[0][0], values[1][0], n_fft=1024, hop_length=256), self.sample_rate)
            if cancelled():
                return
            if not audio.size or not np.isfinite(audio).all():
                raise ValueError("Empty/nonfinite ViFastTts audio")
            # Never amplify. Bound occasional alpha1.5 overshoot before PCM16,
            # rather than silently clipping the model's floating-point output.
            peak = float(np.max(np.abs(audio)))
            audio *= min(1., .98 / peak) if peak else 1.
            if cancelled():
                return
            yield (audio * 32767).astype("<i2").tobytes()

    def close(self):
        self.acoustic = self.vocoder = None
