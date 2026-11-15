"""EMA Lightning in Sonata's serialized ONNX helper; GPL3-or-later adapter.

Frontend/plan/noise/window math adapted from fr0stb1rd/ema-lightning-web app.js,
174f29442e67d73ab15ab9e34412b64affd579cb (Apache2, (c)2026 fr0stb1rd), based
on Canberk Aslan's EMA Lightning. See THIRD_PARTY_NOTICES.txt. No Torch/network.
"""
import json
import math
from pathlib import Path
import re
import threading
import unicodedata
import numpy as np
import onnxruntime as ort
from ema_lightning_profile import verify
from piper_hebrew_engine import _session_options
from text_boundaries import TextBoundaryError

TYPO = str.maketrans({'’': "'", '‘': "'", '“': '"', '”': '"', '–': '-', '—': '-', '…': '...'})


def alphabet(text, vocab):
    text = unicodedata.normalize('NFC', text).translate(TYPO).replace('İ', 'i').replace('I', 'ı').lower()
    result = []
    for ch in text:
        base = ch if ch in 'çğıöşü' else ''.join(c for c in unicodedata.normalize('NFKD', ch)
                                               if not '\u0300' <= c <= '\u036f')
        allowed = base and all(c in vocab for c in base)
        if not allowed and (ch.isalpha() or ch.isnumeric() or unicodedata.category(ch).startswith('M')):
            raise TextBoundaryError('EMA Lightning needs fallback for unsupported text')
        result.append(base if allowed else ' ')
    return re.sub(r'\s+', ' ', ''.join(result)).strip()


def chunks(text, limit=180):
    if len(text) > 16384 or any(len(word) > limit for word in text.split()):
        raise TextBoundaryError('EMA Lightning text/word budget exceeded')
    result = []
    while text:
        cut, pause = len(text), 0.
        if len(text) > limit:
            cut = limit
            for pattern, gap in ((r'[.!?]+["\']*(?= )', .25), (r'[,;:](?= )', .12), (r'\S(?= )', .12)):
                ends = [m.end() for m in re.finditer(pattern, text) if m.start() <= limit]
                if ends:
                    cut, pause = ends[-1], gap
                    break
        part, text = text[:cut].strip(), text[cut:].strip()
        if not any(c.isalpha() for c in part):
            continue
        if not re.sub(r'["\')]+$', '', part).endswith(('.', '!', '?')):
            part = part.rstrip(',;:- ') + '.'
        result.append((part, pause))
    if result:
        result[-1] = (result[-1][0], 0.)
    return result


def word_maps(text):
    starts = [i for i, c in enumerate(text) if c != ' ' and (i == 0 or text[i-1] == ' ')] or [0]
    bounds = [0] + starts[1:] + [len(text)]
    cw, wstart = [], []
    for w, (a, b) in enumerate(zip(bounds, bounds[1:])):
        cw.extend([w]*(b-a))
        wstart.extend([a]*(b-a))
    return cw, wstart


def timeline(cw, durations):
    per = np.zeros(cw[-1]+1, np.float64)
    np.add.at(per, cw, durations.astype(np.float64))
    counts = np.clip(np.floor(per+.5), 1, 250).astype(np.int64)
    frames = int(counts.sum())
    if not 1 <= frames <= 3000:
        raise ValueError('EMA Lightning frame budget exceeded')
    fw = np.repeat(np.arange(len(counts)), counts)
    starts = counts.cumsum()-counts
    fp = ((np.arange(frames)-starts[fw])/counts[fw]).astype(np.float32)
    return fw, fp


def noise(seed, count):
    pairs = (count+1)//2
    a = ((np.arange(1, pairs*2+1, dtype=np.uint64)*0x6D2B79F5+seed)&0xffffffff).astype(np.uint32)
    t = (a^(a>>15))*(1|a)
    t = (t+(t^(t>>7))*(61|t))^t
    uniform = (t^(t>>14)).astype(np.float64)/4294967296.
    radius = np.sqrt(-2*np.log(np.maximum(uniform[0::2], 1e-9)))
    angle = 2*math.pi*uniform[1::2]
    out = np.empty(pairs*2, np.float32)
    out[0::2], out[1::2] = radius*np.cos(angle), radius*np.sin(angle)
    return out[:count]


class EmaLightningEngine:
    sample_rate = 48000

    def __init__(self, config_path):
        self.sessions = []
        path = Path(config_path).resolve()
        config = json.loads(path.read_text('utf-8'))
        if config.get('pipeline') != 'ema_lightning_onnx':
            raise ValueError('EMA requires its explicit pipeline')
        verify(path.parent)
        data = json.loads((path.parent/'vocab.json').read_text('utf-8'))
        self.vocab, self.stoi = set(data['vocab']), data['stoi']
        if data['latent_dim'] != 64 or data['times'] != [0., .25, .5, .75]:
            raise ValueError('EMA vocabulary/config mismatch')
        try:
            for name, inputs in (
                ('text_stage.onnx', ['ids', 'mask']),
                ('sound_stage.onnx', ['h', 'dur', 'mask', 'cw', 'wstart', 'fw', 'fp', 'fmask', 'noise']),
                ('decoder.onnx', ['z'])):
                session = ort.InferenceSession(str(path.parent/name), _session_options(), providers=['CPUExecutionProvider'])
                self.sessions.append(session)
                if [v.name for v in session.get_inputs()] != inputs:
                    raise ValueError('Unexpected EMA graph inputs')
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
        watcher = threading.Thread(target=watch, daemon=True, name='EmaCancel')
        watcher.start()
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
                raise ValueError('Nonfinite EMA output')
            return result
        finally:
            finished.set()
            watcher.join()

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError('EMA Lightning has one fixed voice')
        cancelled = cancel_check or (lambda: False)
        if cancelled():
            return
        if len(text) > 16384:
            raise TextBoundaryError('EMA input budget exceeded')
        # Validate complete request before PCM. Numbers/character names belong
        # to shared root processing; never silently drop leftover digits/scripts.
        planned = chunks(alphabet(text, self.vocab))
        for index, (part, pause) in enumerate(planned):
            ids = np.asarray([[self.stoi.get(c, 1) for c in part]], np.int64)
            mask = np.ones(ids.shape, bool)
            values = self._run(self.sessions[0], {'ids': ids, 'mask': mask}, cancelled)
            if values is None:
                return
            h, dur = values
            if h.shape != (1, len(part), 224) or dur.shape != (1, len(part)):
                raise ValueError('Invalid EMA text output')
            cw, wstart = word_maps(part)
            fw, fp = timeline(cw, dur[0])
            frames = len(fw)
            values = self._run(self.sessions[1], dict(h=h, dur=dur, mask=mask,
                cw=np.asarray([cw], np.int64), wstart=np.asarray([wstart], np.int64),
                fw=fw[None], fp=fp[None], fmask=np.ones((1, frames), bool),
                noise=noise(index, 4*frames*64).reshape(1, 4, frames, 64)), cancelled)
            if values is None:
                return
            latents, = values
            if latents.shape != (1, frames, 64):
                raise ValueError('Invalid EMA latent shape')
            ws = 0
            while ws < frames:
                we = min(frames, ws+(25 if ws == 0 else 100))
                a, b = max(0, ws-8), min(frames, we+8)
                values = self._run(self.sessions[2], {'z': np.ascontiguousarray(latents[:, a:b, :].transpose(0, 2, 1))}, cancelled)
                if values is None:
                    return
                audio, = values
                if audio.shape != (1, (b-a)*1920):
                    raise ValueError('Invalid EMA decoder output')
                clip = audio[0, (ws-a)*1920:(we-a)*1920]
                if not clip.size:
                    raise ValueError('Empty EMA decoder window')
                if cancelled():
                    return
                yield (np.clip(clip, -1., 1.)*32767).astype('<i2').tobytes()
                ws = we
            if pause and not cancelled():
                yield bytes(round(pause*self.sample_rate)*2)

    def close(self):
        self.sessions.clear()
