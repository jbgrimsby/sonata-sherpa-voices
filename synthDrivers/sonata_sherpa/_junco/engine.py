"""ONNX Runtime engine for Flock Speech voices. Needs only numpy and onnxruntime."""
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "models")


def default_threads():
    return max(1, min(4, os.cpu_count() or 1))


def _hann(n):
    return (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32)


_ENV = {}


def istft(real, imag, n_fft=1024, hop=256):
    frames = np.fft.irfft(real + 1j * imag, n_fft, axis=0).astype(np.float32)
    win = _hann(n_fft)
    F_ = frames.shape[1]
    frames *= win[:, None]
    r = n_fft // hop
    n = n_fft + hop * (F_ - 1)
    y = np.zeros(n + n_fft, np.float32)
    f = frames.T.reshape(F_, r, hop)
    for j in range(r):
        y[j * hop:j * hop + F_ * hop] += f[:, j].reshape(-1)
    y = y[:n]
    key = (n_fft, hop, F_)
    env = _ENV.get(key)
    if env is None:
        w2 = np.tile((win * win).reshape(1, r, hop), (F_, 1, 1))
        env = np.zeros(n + n_fft, np.float32)
        for j in range(r):
            env[j * hop:j * hop + F_ * hop] += w2[:, j].reshape(-1)
        env = env[:n]
        # Sonata: retain a small bounded set rather than 65 utterance lengths.
        if len(_ENV) >= 4:
            _ENV.clear()
        _ENV[key] = env
    p = n_fft // 2
    return y[p:n - p] / np.maximum(env[p:n - p], 1e-11)


def _providers(kind, use_coreml):
    """CoreML is used for the vocoder only, when asked for."""
    if kind == "vocoder" and use_coreml:
        import onnxruntime as ort
        if "CoreMLExecutionProvider" in ort.get_available_providers():
            return [("CoreMLExecutionProvider", {"ModelFormat": "MLProgram", "MLComputeUnits": "CPUOnly"}),
                    "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


def find_meta(voice="junco", model_dir=None):
    """Path of a voice's json: models/<voice>/<voice>.json, or the one json in model_dir."""
    if model_dir is None:
        return os.path.join(MODELS, voice, voice + ".json")
    js = [f for f in os.listdir(model_dir) if f.endswith(".json")]
    if not js:
        raise FileNotFoundError(f"no voice .json in {model_dir}")
    pick = voice + ".json" if voice + ".json" in js else sorted(js)[0]
    return os.path.join(model_dir, pick)


class Engine:
    def __init__(self, meta_path, threads=None, coreml=None):
        import onnxruntime as ort
        d = os.path.dirname(os.path.abspath(meta_path))
        with open(meta_path) as f:
            self.meta = json.load(f)
        self.sr, self.hop = self.meta["sample_rate"], self.meta["hop"]
        self.tag_ids = np.array(sorted((self.meta.get("tags") or {}).values()), np.int64)
        self.mean = np.float32(self.meta["mean"])
        self.std = np.float32(self.meta["std"])
        coreml = bool(coreml)
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads or default_threads()
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.log_severity_level = 3
        files = self.meta.get("files", {"encoder": "encoder.onnx", "decoder": "decoder.onnx",
                                        "vocoder": "vocoder.onnx"})
        self.enc, self.dec, self.voc = (
            ort.InferenceSession(os.path.join(d, files[k]), so, providers=_providers(k, coreml))
            for k in ("encoder", "decoder", "vocoder"))
        self._ins = [[i.name for i in s.get_inputs()] for s in (self.enc, self.dec, self.voc)]

    def _run(self, k, *xs):
        return [self.enc, self.dec, self.voc][k].run(None, dict(zip(self._ins[k], xs)))

    def mel(self, ids, steps=None, g=None, z=None, s=None, speed=1.0, rng=None, tag_len=None, tag_pad=None):
        """Phoneme ids -> (normalised mel, number of frames)."""
        dflt = self.meta["defaults"]
        steps = dflt["n_steps"] if steps is None else int(steps)
        g = dflt["g"] if g is None else g
        z = dflt["z"] if z is None else z
        s = dflt["s"] if s is None else s
        rng = np.random.default_rng(0) if rng is None else rng
        ids = np.asarray(ids, np.int64)
        a, b = self._run(0, ids[None])
        d = np.exp(b[0, 0]) / speed
        tag_len = dflt.get("tag_len", 1.0) if tag_len is None else tag_len
        tag_pad = dflt.get("tag_pad", 1.0) if tag_pad is None else tag_pad
        if len(self.tag_ids) and (tag_len != 1.0 or tag_pad != 1.0):
            at = np.isin(ids, self.tag_ids)
            near = np.zeros_like(at)
            near[1:] |= at[:-1]
            near[:-1] |= at[1:]
            d = np.where(at, d * tag_len, np.where(near & ~at, d * tag_pad, d))
        w = np.ceil(d).astype(np.int64)
        tot = int(w.sum())
        n = max(tot, 4)
        F_ = (n + 3) // 4 * 4
        c = np.zeros((1, 100, F_), np.float32)
        c[0, :, :tot] = np.repeat(a[0], w, axis=1)
        mask = np.zeros((1, 1, F_), np.float32)
        mask[..., :n] = 1.0
        x = rng.standard_normal((1, 100, F_)).astype(np.float32) * np.float32(z)
        ts = np.linspace(0, 1, steps + 1).astype(np.float32)
        if s:
            ts = (ts + s * (np.cos(np.pi / 2 * ts) - 1 + ts)).astype(np.float32)
        gv = np.array([g], np.float32)
        for i in range(steps):
            x = x + (ts[i + 1] - ts[i]) * self._run(1, x, c, mask, ts[i:i + 1], gv)[0]
        return (x * mask)[0], n

    def vocode(self, mel, n=None):
        """Normalised mel -> float32 audio at 24 kHz."""
        n = mel.shape[1] if n is None else n
        real, imag = self._run(2, (mel * self.std + self.mean)[None].astype(np.float32))
        y = istft(real[0], imag[0], self.meta["n_fft"], self.hop)[:n * self.hop]
        k = min(len(y) // 4, int(0.008 * self.sr))
        if k > 1:
            r = np.sin(np.linspace(0, np.pi / 2, k, dtype=np.float32)) ** 2
            y[:k] *= r
            y[-k:] *= r[::-1]
        return y
