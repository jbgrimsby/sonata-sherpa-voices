"""Explicit four-layer Mandarin ONNX contract, not a fallback for other Pocket.

Sonata owns scheduling, root text expansion, IPC and playback. This adapter owns
the publisher's split prefill/step graphs and stateful 80ms Mimi decoder. No
model-supplied Python, pickle or Torch is loaded.
"""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import math
import os
import re
from pathlib import Path
import threading
import time
import uuid
import zipfile

import numpy as np
import onnxruntime as ort
import sentencepiece

try:
    from .text_boundaries import word_boundaries, TextBoundaryError
    from .pocket_variants import companion_directory, filesystem_path
except ImportError:
    from text_boundaries import word_boundaries, TextBoundaryError
    from pocket_variants import companion_directory, filesystem_path


FILES = ('conditioner.onnx', 'flowlm_prefill.onnx', 'flowlm_step.onnx',
         'flowlm_shared.data', 'mimi_decode_int8.onnx', 'mimi_encode.onnx',
         'ort_glue.npz', 'tokenizer.model')
ARCHITECTURE = 'mandarin-4l-r23'


def digest(path):
    with open(filesystem_path(path), 'rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def normalize_text(text):
    # Root processing already expands numbers/letters. Only adapt punctuation
    # to this checkpoint's Chinese training tokens; do not run a second TN.
    text = str(text).translate(str.maketrans(',!?;:.〇', '，！？；：。零'))
    # The root's digit names are already expanded. This model was trained on
    # ordinary joined Han text, not isolated numeric tokens with ASCII spaces.
    # Join only adjacent digit names; preserve all digits, words and other gaps.
    return re.sub(r'(?<=[零一二三四五六七八九])\s+(?=[零一二三四五六七八九])', '', text)


def resample_reference(signal, original_rate, target_rate=24000):
    """NumPy polyphase FIR, matching the prototype's SciPy Kaiser5 reference.

    Evaluate only the nonzero taps for each output sample, in bounded blocks;
    neither a zero-stuffed recording nor a SciPy/Torch runtime is needed.
    """
    if original_rate == target_rate:
        return signal.astype('float32',copy=True)
    common=math.gcd(original_rate,target_rate)
    up,down=target_rate//common,original_rate//common
    maximum=max(up,down)
    if maximum>192000:raise ValueError('Unsupported reference sample rate')
    half=10*maximum
    taps=np.sinc(np.arange(-half,half+1,dtype='float64')/maximum)*np.kaiser(2*half+1,5.)
    taps=(taps/taps.sum()*up).astype('float32')
    count=(len(signal)*up+down-1)//down
    output=np.empty(count,'float32')
    offsets=np.arange((2*half)//up+2)
    for start in range(0,count,4096):
        positions=np.arange(start,min(count,start+4096),dtype='int64')*down+half
        indices=positions[:,None]//up-offsets[None,:]
        tap_indices=positions[:,None]-indices*up
        valid=(indices>=0)&(indices<len(signal))&(tap_indices>=0)&(tap_indices<len(taps))
        values=signal[np.clip(indices,0,len(signal)-1)]*taps[np.clip(tap_indices,0,len(taps)-1)]
        output[start:start+len(positions)]=(values*valid).sum(axis=1)
    return output


def plan_text(text, tokenizer, cancel_check=None):
    text = normalize_text(text)
    if not text.strip():
        return []
    if len(text) > 1024:
        raise TextBoundaryError('Mandarin request exceeds bounded planning window')
    pieces = []
    while text:
        if cancel_check and cancel_check():
            return []
        if len(tokenizer.encode(text, out_type=int)) <= 32:
            pieces.append(text)
            break
        fitting, punctuation = 0, 0
        for cut in sorted(set(word_boundaries(text) + [len(text)])):
            if cut <= 0:
                continue
            count = len(tokenizer.encode(text[:cut], out_type=int))
            if count <= 48:
                fitting = cut
                if 12 <= count <= 32 and text[cut-1] in '，。！？；、：':
                    punctuation = cut
        cut = punctuation or fitting
        if not cut:
            raise TextBoundaryError('One lexical unit exceeds Mandarin token budget')
        pieces.append(text[:cut])
        text = text[cut:]
    if len(pieces) > 1 and len(tokenizer.encode(pieces[-1], out_type=int)) < 12:
        if len(tokenizer.encode(pieces[-2] + pieces[-1], out_type=int)) <= 48:
            pieces[-2:] = [pieces[-2] + pieces[-1]]
    return pieces


def initial_decoder_state():
    shapes = dict(up_partial=(512, 16), d0_prev=(512, 6), d2_partial=(256, 6),
                  d3a_prev=(256, 2), d5_partial=(128, 5), d6a_prev=(128, 2),
                  d8_partial=(64, 4), d9a_prev=(64, 2), d11_prev=(64, 2))
    state = {key: np.zeros(shape, 'float32') for key, shape in shapes.items()}
    for layer in range(2):
        state[f'a{layer}_offset'] = np.array(0, 'int64')
        for axis in ('k', 'v'):
            state[f'a{layer}_{axis}'] = np.zeros((0, 8, 64), 'float32')
    return state


@dataclass(frozen=True)
class PreparedMandarinVoice:
    state: dict
    cache_path: Path
    fingerprint: str


class PocketMandarin:
    reference_seconds = 6
    sample_rate = 24000
    conditioning_dim = 1024
    # EOS threshold is baked into this graph's contract, not April's -2 rule.
    fixed_eos_threshold = 0.0
    fixed_lsd_steps = 1

    @property
    def lsd_steps(self):
        return self.fixed_lsd_steps

    @lsd_steps.setter
    def lsd_steps(self, value):
        if int(value) < 1:
            raise ValueError('Pocket sampler steps must be positive')
        self.requested_lsd_steps = int(value)

    def __init__(self, models_dir, language=None, tokenizer_path=None,
                 precision='int8', temperature=.3, lsd_steps=4, eos_threshold=0.):
        self.bundle_dir = Path(models_dir)
        metadata = json.loads((self.bundle_dir/'bundle.json').read_text('utf-8'))
        if metadata.get('architecture') != ARCHITECTURE:
            raise ValueError('Not the four-layer Mandarin graph contract')
        self.temperature, self.lsd_steps, self.eos_threshold = temperature, lsd_steps, 0.
        self._voice_cache = OrderedDict()
        self._voice_state_cache = OrderedDict()
        self._lock = threading.RLock()
        self._closed = False
        self.last_stream_metrics = None
        self._sessions = {}
        pins = metadata['files']
        for name in FILES:
            path = self.bundle_dir/name
            if path.stat().st_size != pins[name]['bytes'] or digest(path) != pins[name]['sha256']:
                raise ValueError('Mandarin model asset verification failed: ' + name)
        self._fingerprint = hashlib.sha256((json.dumps(pins, sort_keys=True)+'|reference-window-v1:6').encode()).hexdigest()
        if tokenizer_path and Path(tokenizer_path).resolve() != (self.bundle_dir/'tokenizer.model').resolve():
            raise ValueError('Mandarin requires its matching tokenizer')
        self.tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(self.bundle_dir/'tokenizer.model'))
        with np.load(self.bundle_dir/'ort_glue.npz', allow_pickle=False) as glue:
            self.glue = {key: glue[key].copy() for key in glue.files}
        if self.glue['speaker_proj'].shape != (1024, 32) or not all(np.isfinite(v).all() for v in self.glue.values()):
            raise ValueError('Invalid Mandarin projection/normalization data')
        # Model preparation must warm acoustic inference too, not defer session
        # construction to the first word after an otherwise successful switch.
        for name in ('conditioner.onnx', 'flowlm_prefill.onnx', 'flowlm_step.onnx', 'mimi_decode_int8.onnx'):
            self._session(name)

    def _session(self, name):
        if self._closed:
            raise RuntimeError('Mandarin model is closed')
        if name not in self._sessions:
            options = ort.SessionOptions()
            options.intra_op_num_threads, options.inter_op_num_threads = 2, 1
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            options.add_session_config_entry('session.intra_op.allow_spinning', '0')
            options.add_session_config_entry('session.inter_op.allow_spinning', '0')
            options.log_severity_level = 3
            self._sessions[name] = ort.InferenceSession(str(self.bundle_dir/name), options, providers=['CPUExecutionProvider'])
        return self._sessions[name]

    def _run(self, name, feeds):
        session = self._session(name)
        return dict(zip((o.name for o in session.get_outputs()), session.run(None, feeds)))

    def _prefill(self, past, conditioning):
        offset = past['k_past_0'].shape[1] if past else 0
        if not past:
            past = {f'{axis}_past_{i}': np.zeros((1, 0, 16, 64), 'float32') for i in range(4) for axis in ('k', 'v')}
        length = conditioning.shape[1]
        mask = np.where(np.arange(offset+length)[None, :] <= offset+np.arange(length)[:, None], 0., -1e9).astype('float32')[None, None]
        outputs = self._run('flowlm_prefill.onnx', dict(past, cond=conditioning, mask=mask, offset=np.array([offset], 'float32')))
        return {f'{axis}_past_{i}': np.concatenate((past[f'{axis}_past_{i}'], outputs[f'{axis}_new_{i}']), axis=1) for i in range(4) for axis in ('k', 'v')}

    def encode_voice(self, audio_path):
        import soundfile as sf
        with self._lock, sf.SoundFile(os.fspath(audio_path)) as source:
            rate = source.samplerate
            signal = source.read(frames=rate*self.reference_seconds, dtype='float32', always_2d=True).mean(axis=1)
            if not signal.size or not np.isfinite(signal).all():
                raise ValueError('Empty or nonfinite voice reference')
            if rate != 24000:
                signal = resample_reference(signal,rate)
            peak = float(np.max(np.abs(signal)))
            if peak > 1.:
                signal = signal/peak
            # Publisher's edge-only20ms/RMS1e-3 trim, never internal pauses.
            width, windows = 480, len(signal)//480
            if windows:
                rms = np.sqrt(np.mean(signal[:windows*width].reshape(windows, width)**2, axis=1))
                loud = np.flatnonzero(rms > .001)
                if loud.size:
                    signal = signal[max(0, (int(loud[0])-1)*width):min(len(signal), (int(loud[-1])+1)*width)]
            outputs = self._session('mimi_encode.onnx').run(None, {'wav': signal[None, None]})[0]
            if outputs.ndim != 3 or outputs.shape[0] != 1 or outputs.shape[-1] != 32:
                raise ValueError('Mandarin reference encoder shape mismatch')
            bank = (outputs @ self.glue['speaker_proj'].T).astype('float32')
            if not np.isfinite(bank).all():
                raise ValueError('Nonfinite Mandarin voice bank')
            return bank

    def cache_path_for_voice(self, voice):
        path = Path(voice)
        key = hashlib.sha256((self._fingerprint + digest(path)).encode()).hexdigest()
        return companion_directory(path)/('mandarin-'+key+'.npz')

    def remove_voice_cache(self, voice):
        try:
            Path(filesystem_path(self.cache_path_for_voice(voice))).unlink()
            return True
        except FileNotFoundError:
            return False

    def prepare_voice_state(self, voice):
        if isinstance(voice, PreparedMandarinVoice):
            if voice.fingerprint != self._fingerprint:
                raise ValueError('Voice state belongs to a different Mandarin checkpoint')
            return voice
        with self._lock:
            path = Path(voice)
            if path.suffix.casefold() != '.npy':
                raise ValueError('Mandarin requires a bank created by its own encoder')
            cache = self.cache_path_for_voice(path)
            io_cache = Path(filesystem_path(cache))
            key = str(cache)
            if key in self._voice_state_cache:
                self._voice_state_cache.move_to_end(key)
                return self._voice_state_cache[key]
            bank = np.load(path, allow_pickle=False)
            if bank.ndim != 3 or bank.shape[0] != 1 or not 1 <= bank.shape[1] <= 400 or bank.shape[-1] != 1024 or not np.isfinite(bank).all():
                raise ValueError('Invalid Mandarin voice-bank dimensions or samples')
            bank = bank[:, :75, :]  # 6 seconds at 12.5 Hz; original NPY untouched.
            state = None
            try:
                # Caches contain only bounded numeric tensors, never objects.
                if io_cache.stat().st_size <= 32_000_000:
                    with np.load(io_cache, allow_pickle=False) as stored:
                        state = {k: stored[k] for k in stored.files}
                    if set(state) != {f'{a}_past_{i}' for a in ('k','v') for i in range(4)} or any(
                            v.shape != (1, bank.shape[1]+1, 16, 64) or v.dtype != np.float32 or not np.isfinite(v).all() for v in state.values()):
                        state = None
            except (OSError, ValueError, EOFError, zipfile.BadZipFile):
                state = None
            if state is None:
                state = self._prefill({}, np.concatenate((self.glue['bos_before_voice'], bank), axis=1))
                io_cache.parent.mkdir(parents=True, exist_ok=True)
                temporary = io_cache.with_name(io_cache.name+'.'+uuid.uuid4().hex+'.tmp')
                try:
                    with temporary.open('xb') as output:
                        np.savez(output, **state)
                    os.replace(temporary, io_cache)
                finally:
                    temporary.unlink(missing_ok=True)
            prepared = PreparedMandarinVoice(state, cache, self._fingerprint)
            self._voice_state_cache[key] = prepared
            while len(self._voice_state_cache) > 4:
                self._voice_state_cache.popitem(last=False)
            return prepared

    prepare_voice_cache = prepare_voice_state

    def prepare_audition(self, embedding, cache_root):
        """Build temporary conditioning with no bank or persistent voice cache."""
        bank = np.asarray(embedding, dtype=np.float32)
        if bank.ndim != 3 or bank.shape[0] != 1 or not 1 <= bank.shape[1] <= 400 or bank.shape[-1] != 1024 or not np.isfinite(bank).all():
            raise ValueError('Invalid Mandarin audition embedding')
        bank = bank[:, :75, :]
        with self._lock:
            state = self._prefill({}, np.concatenate((self.glue['bos_before_voice'], bank), axis=1))
        return PreparedMandarinVoice(state, Path(cache_root)/'audition.npz', self._fingerprint)

    def stream(self, text, voice, target_buffer_sec=None, cancel_check=None,
               playback_speed=1., max_chunk_frames=4):
        cancelled = cancel_check or (lambda: False)
        with self._lock:
            pieces = plan_text(text, self.tokenizer, cancelled)
            if not pieces or cancelled():
                return
            temperature = float(self.temperature)
            if not math.isfinite(temperature) or not 0 <= temperature <= 2:
                raise ValueError('Invalid Mandarin temperature')
            prepared = self.prepare_voice_state(voice)
            started, frames, first = time.perf_counter(), 0, None
            self.last_stream_metrics = None
            for text_piece in pieces:
                if cancelled(): return
                tokens = np.array([self.tokenizer.encode(text_piece, out_type=int)], 'int64')
                embeddings = self._session('conditioner.onnx').run(None, {'tokens': tokens})[0]
                if cancelled(): return
                past = self._prefill(prepared.state, embeddings)
                state, pending = initial_decoder_state(), []
                rng = np.random.default_rng(42) if temperature == 0 else np.random.default_rng()
                latent = np.full((1, 1, 32), np.nan, 'float32')  # trained BOS sentinel
                eos = None
                maximum = min(600, max(100, tokens.size*8+50))
                for frame in range(maximum):
                    if cancelled(): return
                    outputs = self._run('flowlm_step.onnx', dict(past, latent=latent,
                        noise=(rng.standard_normal((1,32))*math.sqrt(temperature)).astype('float32'),
                        offset=np.array([past['k_past_0'].shape[1]], 'float32')))
                    if cancelled(): return
                    logit = float(outputs['eos_logit'].reshape(-1)[0])
                    if not math.isfinite(logit): raise ValueError('Nonfinite Mandarin EOS')
                    if logit > self.fixed_eos_threshold and eos is None: eos = frame
                    if eos is not None and frame >= eos+5: break
                    latent = outputs['latent_out'].reshape(1,1,32)
                    if not np.isfinite(latent).all(): raise ValueError('Nonfinite Mandarin latent')
                    past = {f'{a}_past_{i}': np.concatenate((past[f'{a}_past_{i}'],outputs[f'{a}_new_{i}']),axis=1) for i in range(4) for a in ('k','v')}
                    decoded = self._run('mimi_decode_int8.onnx', dict(state,
                        latent=(latent[0]*self.glue['emb_std']+self.glue['emb_mean']).astype('float32')))
                    if cancelled(): return
                    audio = decoded['audio'].reshape(-1)
                    if audio.size != 1920 or not np.isfinite(audio).all(): raise ValueError('Invalid Mandarin PCM')
                    state = {k: decoded[k+'_out'] for k in state}
                    pending.append(audio); frames += 1
                    if len(pending) >= max(1,min(4,int(max_chunk_frames))):
                        if first is None: first = (time.perf_counter()-started)*1000
                        yield np.concatenate(pending)
                        pending = []
                else:
                    raise RuntimeError(f'Mandarin reached its frame safety limit before EOS ({tokens.size} tokens, {maximum} frames)')
                if pending and not cancelled():
                    if first is None: first = (time.perf_counter()-started)*1000
                    yield np.concatenate(pending)
            self.last_stream_metrics = dict(first_audio_ms=first,frames=frames,
                lsd_steps=1,requested_lsd_steps=self.requested_lsd_steps,
                temperature=temperature,eos_threshold=self.fixed_eos_threshold,
                sampler_constraint='publisher fused one-step flow/AR graph',
                generation_ms=(time.perf_counter()-started)*1000,decoded_audio_sec=frames*.08,
                production_factor=frames*.08/max(.001,time.perf_counter()-started),
                playback_speed=playback_speed,target_buffer_sec=target_buffer_sec or 0.)

    def close(self):
        with self._lock:
            self._sessions.clear()
            self._voice_cache.clear()
            self._voice_state_cache.clear()
            self._closed = True
