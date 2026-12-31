"""ctypes adapter for the experimental PocketTTS.cpp backend."""

import ctypes
import hashlib
import importlib.util
import json
import os
import threading
import time
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

import numpy as np

try:
    from . import pocket_text_policy, pocket_reference_policy
except ImportError:
    _policy_spec = importlib.util.spec_from_file_location(
        'sonata_helper_pocket_text_policy', Path(__file__).resolve().with_name('pocket_text_policy.py'))
    pocket_text_policy = importlib.util.module_from_spec(_policy_spec)
    _policy_spec.loader.exec_module(pocket_text_policy)
    _reference_spec = importlib.util.spec_from_file_location(
        'sonata_helper_pocket_reference_policy', Path(__file__).resolve().with_name('pocket_reference_policy.py'))
    pocket_reference_policy = importlib.util.module_from_spec(_reference_spec)
    _reference_spec.loader.exec_module(pocket_reference_policy)

try:
    from .pocket_voice_state import (
        convert_safetensors_voice,
        state_identity_embedding,
        validate_native_cache,
    )
except ImportError:
    _voice_state_spec = importlib.util.spec_from_file_location(
        "sonata_helper_pocket_voice_state",
        Path(__file__).resolve().with_name("pocket_voice_state.py"),
    )
    _voice_state_module = importlib.util.module_from_spec(_voice_state_spec)
    _voice_state_spec.loader.exec_module(_voice_state_module)
    convert_safetensors_voice = _voice_state_module.convert_safetensors_voice
    state_identity_embedding = _voice_state_module.state_identity_embedding
    validate_native_cache = _voice_state_module.validate_native_cache


_CACHE_FORMAT_VERSION = 1


def eos_startup_frames(metadata):
    """Reference EOS startup contract for the exact qualified WER-RL export."""
    if (metadata.get('language') == 'en-wer-rl-6l-202610'
            and metadata.get('upstream_model') == 'english_2026-10_wer_rl'
            and metadata.get('upstream_revision') == '64d365c78d353ddeadadf12dd2a2baaeeb7ae602'
            and metadata.get('upstream_checkpoint_sha256') == '6ab9e0744a4f466f8600269cd5c079efc59f4f4d7eaf937af92515c687c64c50'
            and metadata.get('conditioning_dim') == 1024
            and metadata.get('latent_dim') == 32
            and metadata.get('sample_rate') == 24000
            and metadata.get('frame_rate') == 12.5):
        return 6
    return 0


def standard_eos_startup_frames(directory, language, metadata):
    """Recognize the exact old QA-named Standard export,not similar models.

    Its archived metadata predates upstream identity fields. Verify every member
    against the shipped authenticated revision before applying the same contract.
    Do not rewrite archive metadata or infer identity from a folder/display name.
    """
    if language!='en-wer-rl-6l-202610' or any(metadata.get(k)!=v for k,v in {
            'language':'qa-wer-rl','bundle_name':'qa-wer-rl','conditioning_dim':1024,
            'latent_dim':32,'sample_rate':24000,'frame_rate':12.5}.items()):return 0
    try:
        manifest=Path(__file__).resolve().parents[2]/'resources/pocket_wer_standard_files.json'
        declared=json.loads(manifest.read_text('utf8'))
        names={'bundle.json','bos_before_voice.npy','flow_lm_main_int8.onnx',
               'flow_lm_flow_int8.onnx','mimi_decoder_int8.onnx','mimi_encoder.onnx',
               'text_conditioner.onnx','tokenizer.model','NOTICE.txt'}
        rows=declared['files']
        if declared.get('model_revision')!='64d365c78d353ddeadadf12dd2a2baaeeb7ae602' or len(rows)!=len(names) or {r['path']for r in rows}!=names:return 0
        for row in rows:
            path=Path(directory)/row['path']
            if not path.is_file()or path.is_symlink()or path.stat().st_size!=row['size']:return 0
            with path.open('rb')as source:
                if hashlib.file_digest(source,'sha256').hexdigest()!=row['sha256']:return 0
        return 6
    except (OSError,ValueError,TypeError,KeyError):return 0


def create_pocket_engine(**arguments):
    """Choose an explicit graph contract; never recover a broken C DLL in Python."""
    folder = Path(arguments['models_dir'])
    candidate = folder / arguments.get('language', '')
    if candidate.is_dir():
        folder = candidate
    metadata = json.loads((folder/'bundle.json').read_text(encoding='utf-8'))
    if metadata.get('architecture') == 'mandarin-4l-r23':
        try:
            from .pocket_mandarin_engine import PocketMandarin
        except ImportError:
            from pocket_mandarin_engine import PocketMandarin
        return PocketMandarin(**dict(arguments, models_dir=folder))
    return PocketTTSCpp(**arguments)


@dataclass(frozen=True)
class PreparedPocketVoice:
    embedding: np.ndarray
    cache_path: Path
    direct_state: bool = False


class PocketTTSCpp:
    """Expose PocketTTS.cpp through the interface used by Sonata's helper."""

    def __init__(
        self,
        models_dir,
        language="english_2026-04",
        tokenizer_path=None,
        precision="int8",
        temperature=0.1,
        lsd_steps=4,
        eos_threshold=-2.0,
    ):
        models_root = Path(models_dir)
        candidate = models_root / language
        self.bundle_dir = candidate if candidate.is_dir() else models_root
        # Add-on upgrades normally migrate offline during onInstall. Also cover
        # manual source copies before loading a recognized installed Big Fast.
        if self.bundle_dir.name in ('onnx', 'fastdec-onnx') and (self.bundle_dir.parent/'voice.json').is_file():
            spec = importlib.util.spec_from_file_location('_sonata_cpp_fastdec',
                Path(__file__).resolve().parents[2]/'libs/sonata_pocket_fastdec.py')
            fastdec = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(fastdec)
            fastdec.upgrade_existing(Path(__file__).resolve().parents[2], self.bundle_dir.parent)
        metadata = json.loads((self.bundle_dir / "bundle.json").read_text(encoding="utf-8"))
        self.sample_rate = int(metadata.get("sample_rate", 24000))
        self.temperature = float(temperature)
        self.lsd_steps = int(lsd_steps)
        if self.lsd_steps == 4:
            from sonata_pocket_parameters import internal_steps
            self.lsd_steps = internal_steps(language)
        self.eos_threshold = float(eos_threshold)
        self.eos_startup_frames = (eos_startup_frames(metadata) or
            standard_eos_startup_frames(self.bundle_dir,language,metadata))
        self.append_terminal_punctuation = bool(
            metadata.get("append_terminal_punctuation", True)
        )
        self.precision = str(precision)
        self.text_policy = pocket_text_policy.for_bundle(language,metadata.get('sonata_text_policy', {}))
        self.reference_seconds = pocket_reference_policy.seconds(language, metadata)
        self.reference_frame_rate = float(metadata.get('frame_rate', 12.5))
        self._africa_languages=tuple(metadata.get('africa_languages', ())) if metadata.get('model_family')=='africa_tts' else ()
        if self._africa_languages:
            # Default/audition consumers must not admit the failed universal4
            # candidate. Explicit private numerical probes can still exercise
            # the existing native sampler;user requests are held by ModelHost.
            self.lsd_steps = 1
            self.fixed_eos_threshold=-4.
            from sonata_africa_codeswitch import prewarm
            prewarm()  # Helper/audition model-loading worker,not NVDA's UI thread.
            self.set_africa_language(language)
        self._bank_scoped_cache = 'sonata_text_policy' in metadata
        self.eos_extra_frames = int(self.text_policy.get('eos_extra_frames', -1))
        self._policy_tokenizer = None
        if self.text_policy.get('max_prompt_tokens'):
            import sentencepiece
            self._policy_tokenizer = sentencepiece.SentencePieceProcessor(
                model_file=str(tokenizer_path or self.bundle_dir / metadata['tokenizer_file']))
        self.conditioning_dim = int(metadata.get("conditioning_dim", 1024))
        precision_suffix = "_int8" if self.precision == "int8" else ""
        self._flow_model_path = self.bundle_dir / f"flow_lm_main{precision_suffix}.onnx"
        self.last_stream_metrics = None
        self._stream_lock = threading.RLock()
        self._active_stream = None

        self._bos = None
        bos_file = metadata.get("bos_before_voice_file")
        if metadata.get("insert_bos_before_voice") and bos_file:
            self._bos = np.load(self.bundle_dir / bos_file).astype(np.float32)

        runtime_dir = Path(__file__).resolve().parent / "pocket_cpp"
        engine_dir = Path(__file__).resolve().parent / "engine"
        self._dll_directory = os.add_dll_directory(str(engine_dir))
        library=metadata.get('native_library','pocket_tts.dll')
        if library not in ('pocket_tts.dll','pocket_africa_tts.dll'):
            raise ValueError('Unknown bundled Pocket native library')
        self._dll = ctypes.CDLL(str(runtime_dir / library))
        self._bind_api()
        tokenizer = Path(tokenizer_path) if tokenizer_path else self.bundle_dir / metadata["tokenizer_file"]
        self._handle = self._dll.ptt_create(
            os.fsencode(self.bundle_dir),
            os.fsencode(self.bundle_dir),
            os.fsencode(tokenizer),
            precision.encode("ascii"),
            ctypes.c_float(self.temperature),
            self.lsd_steps,
            2,
        )
        if not self._handle:
            raise RuntimeError("PocketTTS.cpp could not initialize")
        if self.eos_startup_frames:
            try:
                setter = self._dll.ptt_set_eos_startup_frames
                setter.argtypes = [ctypes.c_void_p, ctypes.c_int]
                setter.restype = ctypes.c_int
                if setter(self._handle, self.eos_startup_frames):
                    raise RuntimeError('Pocket native EOS startup contract rejected')
            except Exception:
                self.close()
                raise
        self._trace_reader = getattr(self._dll, 'ptt_get_last_stream_trace', None)
        if self._trace_reader is not None:
            self._trace_reader.argtypes = [ctypes.c_void_p]
            self._trace_reader.restype = ctypes.c_char_p
        if metadata.get('requires_verbatim_ipa'):
            try:
                setter=self._dll.ptt_set_verbatim_text
                setter.argtypes=[ctypes.c_void_p,ctypes.c_int]
                setter.restype=ctypes.c_int
                if setter(self._handle,1):
                    raise ValueError('Native IPA contract rejected')
                if self._africa_languages:
                    snapshot=self._dll.ptt_set_snapshot_compaction
                    snapshot.argtypes=[ctypes.c_void_p,ctypes.c_int]
                    snapshot.restype=ctypes.c_int
                    if snapshot(self._handle,0):
                        raise ValueError('Native Africa full-snapshot contract rejected')
            except Exception:
                self.close()
                raise
        if 'native_text_options' in self.text_policy:
            options = self.text_policy['native_text_options']
            try:
                setter = self._dll.ptt_set_text_options
                setter.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
                setter.restype = ctypes.c_int
                result = setter(self._handle, int(options['pad_short']),
                                int(options['short_eos']), int(options['long_eos']))
                if result != 0:
                    raise ValueError('Native text options rejected')
            except Exception:
                self.close()
                raise

    def set_africa_language(self,bundle):
        from sonata_africa import language
        code=language(bundle)
        if code not in self._africa_languages:
            raise ValueError('Language does not belong to this Africa model')
        self.text_policy['africa_language']=code
        self.reference_seconds = pocket_reference_policy.seconds('africa-tts-'+code)

    def validate_text(self,text):
        if self._africa_languages and any(ch.isdecimal() for ch in str(text)):
            raise pocket_text_policy.unsupported('Africa TTS requires expanded number words')

    def _bind_api(self):
        float_pointer = ctypes.POINTER(ctypes.c_float)
        self._dll.ptt_create.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_float, ctypes.c_int, ctypes.c_int,
        ]
        self._dll.ptt_create.restype = ctypes.c_void_p
        self._dll.ptt_destroy.argtypes = [ctypes.c_void_p]
        self._dll.ptt_set_generation_options.argtypes = [
            ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.c_float,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ]
        self._dll.ptt_set_generation_options.restype = ctypes.c_int
        self._dll.ptt_prepare_embedding_cache.argtypes = [
            ctypes.c_void_p, float_pointer, ctypes.c_int, ctypes.c_int, ctypes.c_char_p,
        ]
        self._dll.ptt_prepare_embedding_cache.restype = ctypes.c_int
        self._dll.ptt_stream_start_embedding.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, float_pointer,
            ctypes.c_int, ctypes.c_int,
        ]
        self._dll.ptt_stream_start_embedding.restype = ctypes.c_void_p
        self._dll.ptt_stream_start_embedding_cached.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, float_pointer,
            ctypes.c_int, ctypes.c_int, ctypes.c_char_p,
        ]
        self._dll.ptt_stream_start_embedding_cached.restype = ctypes.c_void_p
        self._dll.ptt_stream_start.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p,
        ]
        self._dll.ptt_stream_start.restype = ctypes.c_void_p
        self._dll.ptt_stream_read.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(float_pointer), ctypes.POINTER(ctypes.c_int),
        ]
        self._dll.ptt_stream_read.restype = ctypes.c_int
        self._dll.ptt_stream_cancel.argtypes = [ctypes.c_void_p]
        self._dll.ptt_stream_end.argtypes = [ctypes.c_void_p]
        self._dll.ptt_free_audio.argtypes = [float_pointer]
        self._dll.ptt_encode_voice_file.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p,
            ctypes.POINTER(float_pointer), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
        ]
        self._dll.ptt_encode_voice_file.restype = ctypes.c_int

    def encode_voice(self, audio_path):
        """Encode a recording with the same C++ Mimi runtime used for speech."""
        with ExitStack() as contexts:
            # Bound qualified checkpoints, including direct directory cloning.
            # Keep originals intact and leave default-window models unchanged.
            duration = getattr(self, 'reference_seconds', 30)
            if getattr(self,'text_policy',{}).get('normalization')=='persian':
                duration = min(duration, 5)
            african = bool(getattr(self, '_africa_languages', ()))
            if duration < 30 or african:
                import soundfile as sf
                with sf.SoundFile(os.fspath(audio_path)) as recording:
                    limit=int(duration*recording.samplerate)
                    if len(recording)>limit or african:
                        samples=recording.read(frames=limit,dtype='float32',always_2d=True)
                        if african:
                            from sonata_africa_audio import trim_silence
                            samples=trim_silence(samples.mean(axis=1),recording.samplerate)
                        folder=contexts.enter_context(tempfile.TemporaryDirectory(prefix='pocket-model-reference-'))
                        target=Path(folder)/'reference.wav'
                        sf.write(target,samples,recording.samplerate,subtype='FLOAT')
                        audio_path=target
            return self._encode_voice_file(audio_path)

    def encode_prepared_voice(self,audio_path,preparation):
        """Encode an owned, hash-bound African reference without a second trim."""
        if (not getattr(self,'_africa_languages',()) or not isinstance(preparation,dict)
                or preparation.get('preparation_policy')!='nonenglish-speech-ends-quiet-gaps-v1'
                or preparation.get('decision')!='prepared'
                or preparation.get('quiet_edge_policy')!='near-zero-pcm-edges-20ms-v1'
                or self._hash_file(audio_path)!=preparation.get('prepared_sha256')):
            raise ValueError('Unverified prepared African voice reference')
        import soundfile as sf
        with sf.SoundFile(os.fspath(audio_path))as recording:
            maximum=preparation.get('maximum_seconds')
            if (type(maximum)not in(int,float) or not 1<=maximum<=10
                    or recording.frames!=preparation.get('prepared_frames')
                    or recording.samplerate!=preparation.get('samplerate')
                    or recording.channels not in(1,2) or not 0<recording.frames<=maximum*recording.samplerate):
                raise ValueError('Invalid prepared African reference dimensions')
        return self._encode_voice_file(audio_path)

    def _encode_voice_file(self, audio_path):
        samples = ctypes.POINTER(ctypes.c_float)()
        frames = ctypes.c_int()
        dimensions = ctypes.c_int()
        result = self._dll.ptt_encode_voice_file(
            self._handle,
            os.fsencode(os.fspath(audio_path)),
            ctypes.byref(samples),
            ctypes.byref(frames),
            ctypes.byref(dimensions),
        )
        if result != 0 or not samples or frames.value <= 0 or dimensions.value <= 0:
            raise RuntimeError("PocketTTS.cpp could not encode the voice recording")
        try:
            flat = np.ctypeslib.as_array(
                samples,
                shape=(frames.value * dimensions.value,),
            ).copy()
        finally:
            self._dll.ptt_free_audio(samples)
        return flat.reshape(1, frames.value, dimensions.value)

    def cache_path_for_voice(self, voice):
        """Return the persistent conditioning cache owned by a voice bank."""
        return self.prepare_voice_state(voice).cache_path

    def remove_voice_cache(self, voice):
        """Remove the persistent conditioning cache for one voice bank."""
        path = self.cache_path_for_voice(voice)
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False

    def prepare_voice_state(self, voice):
        if isinstance(voice, PreparedPocketVoice):
            return voice
        if isinstance(voice, np.ndarray):
            # ModelHost pins the prepared state and passes it back to stream().
            # Do not prepend the April BOS embedding a second time.
            value = pocket_reference_policy.trim(voice, getattr(self,'reference_seconds',30),
                getattr(self,'reference_frame_rate',12.5), int(self._bos is not None))
            return PreparedPocketVoice(
                np.ascontiguousarray(value, dtype=np.float32),
                self._cache_path_for_embedding(value),
            )
        else:
            path = Path(voice)
            if path.suffix.lower() == ".safetensors":
                cache_path = self._cache_path_for_state(path)
                if not cache_path.is_file() or not validate_native_cache(
                    cache_path, self._flow_model_path
                ):
                    duration = getattr(self,'reference_seconds',30)
                    maximum = (pocket_reference_policy.frame_limit(duration, getattr(self,'reference_frame_rate',12.5))
                               + int(self._bos is not None)) if duration < 30 else None
                    if maximum is None:
                        convert_safetensors_voice(path, self._flow_model_path, cache_path)
                    else:
                        convert_safetensors_voice(path, self._flow_model_path, cache_path, max_tokens=maximum)
                if not validate_native_cache(cache_path, self._flow_model_path):
                    raise RuntimeError("The converted Pocket voice state is invalid")
                return PreparedPocketVoice(
                    np.ascontiguousarray(
                        state_identity_embedding(path, self.conditioning_dim),
                        dtype=np.float32,
                    ),
                    cache_path,
                    True,
                )
            if path.suffix.lower() != ".npy":
                raise ValueError("PocketTTS.cpp requires a Sonata voice bank or saved voice state")
            embeddings = np.load(path)
        embeddings = np.asarray(embeddings, dtype=np.float32)
        while embeddings.ndim > 3:
            embeddings = embeddings.squeeze(0)
        if embeddings.ndim < 3:
            embeddings = embeddings.reshape(1, -1, embeddings.shape[-1])
        embeddings = pocket_reference_policy.trim(embeddings, getattr(self,'reference_seconds',30),
            getattr(self,'reference_frame_rate',12.5))
        if self._bos is not None:
            embeddings = np.concatenate([self._bos, embeddings], axis=1)
        embeddings = np.ascontiguousarray(embeddings, dtype=np.float32)
        return PreparedPocketVoice(embeddings, self._cache_path_for_bank(path, embeddings))

    def prepare_audition(self, embedding, cache_root):
        """Condition a raw encoder result without creating a selectable bank."""
        value = np.asarray(embedding, dtype=np.float32)
        if value.ndim != 3 or value.shape[0] != 1 or value.shape[1] < 1 or value.shape[-1] != self.conditioning_dim or not np.isfinite(value).all():
            raise ValueError('Invalid Pocket audition embedding')
        value = pocket_reference_policy.trim(value, getattr(self,'reference_seconds',30),
            getattr(self,'reference_frame_rate',12.5))
        if self._bos is not None:
            value = np.concatenate([self._bos, value], axis=1)
        value = np.ascontiguousarray(value, dtype=np.float32)
        Path(cache_root).mkdir(parents=True, exist_ok=True)
        return PreparedPocketVoice(value, self._cache_path_for_embedding(value, cache_root))

    @staticmethod
    def _hash_file(path):
        digest = hashlib.sha256()
        with Path(path).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def _model_fingerprint(self):
        cached = getattr(self, "_cached_model_fingerprint", None)
        if cached:
            return cached
        files = sorted(
            path for path in self.bundle_dir.iterdir()
            if path.is_file()
            and path.name != ".sonata-pocket-model-fingerprint.json"
            and path.suffix.casefold() in {".json", ".model", ".npy", ".onnx"}
        )
        records = [
            {
                "name": path.name,
                "size": path.stat().st_size,
                "mtime_ns": path.stat().st_mtime_ns,
            }
            for path in files
        ]
        record_bytes = json.dumps(records, sort_keys=True, separators=(",", ":")).encode("utf-8")
        record_key = hashlib.sha256(record_bytes).hexdigest()
        manifest_path = self.bundle_dir / ".sonata-pocket-model-fingerprint.json"
        try:
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
            if saved.get("records_key") == record_key and saved.get("fingerprint"):
                self._cached_model_fingerprint = saved["fingerprint"]
                return self._cached_model_fingerprint
        except (FileNotFoundError, OSError, ValueError, TypeError, json.JSONDecodeError):
            pass
        digest = hashlib.sha256()
        for path in files:
            digest.update(path.name.encode("utf-8"))
            digest.update(bytes.fromhex(self._hash_file(path)))
        fingerprint = digest.hexdigest()
        temporary = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
        try:
            temporary.write_text(
                json.dumps(
                    {"records_key": record_key, "fingerprint": fingerprint},
                    sort_keys=True,
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, manifest_path)
        except OSError:
            try:
                temporary.unlink()
            except OSError:
                pass
        self._cached_model_fingerprint = fingerprint
        return fingerprint

    def _cache_path_for_embedding(self, embedding, cache_root=None):
        digest = hashlib.sha256(np.ascontiguousarray(embedding, dtype=np.float32).tobytes()).hexdigest()
        root = Path(cache_root) if cache_root is not None else self.bundle_dir / ".sonata-pocket-kv"
        contract = '|africa-full-snapshot-v1' if getattr(self,'_africa_languages',()) else ''
        contract += pocket_reference_policy.cache_contract(getattr(self,'reference_seconds',30))
        identity = hashlib.sha256(
            f"{_CACHE_FORMAT_VERSION}|{self.precision}|{self._model_fingerprint()}|{digest}{contract}".encode("ascii")
        ).hexdigest()
        return root / f"{identity}.kv"

    def _cache_path_for_bank(self, bank_path, embedding):
        if getattr(self, '_bank_scoped_cache', False):
            try:
                from .pocket_variants import companion_directory
            except ImportError:
                from pocket_variants import companion_directory
            return self._cache_path_for_embedding(embedding, companion_directory(bank_path)/'.sonata-pocket-kv')
        return self._cache_path_for_embedding(
            embedding,
            Path(bank_path).parent / ".sonata-pocket-kv",
        )

    def _cache_path_for_state(self, state_path):
        digest = self._hash_file(state_path)
        root = Path(state_path).parent / ".sonata-pocket-kv"
        identity = hashlib.sha256(
            f"state|{_CACHE_FORMAT_VERSION}|{self.precision}|{self._model_fingerprint()}|{digest}{pocket_reference_policy.cache_contract(getattr(self,'reference_seconds',30))}".encode("ascii")
        ).hexdigest()
        return root / f"{identity}.kv"

    def prepare_voice_cache(self, voice):
        prepared = self.prepare_voice_state(voice)
        if prepared.direct_state:
            return prepared
        embeddings = prepared.embedding
        result = self._dll.ptt_prepare_embedding_cache(
            self._handle,
            embeddings.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            embeddings.shape[1],
            embeddings.shape[2],
            prepared.cache_path.as_posix().encode("utf-8"),
        )
        if result != 0 or not prepared.cache_path.is_file():
            raise RuntimeError("PocketTTS.cpp could not persist the conditioned voice cache")
        return prepared

    def stream(
        self,
        text,
        voice,
        target_buffer_sec=None,
        cancel_check=None,
        playback_speed=1.0,
        max_chunk_frames=4,
        character_mode=False,
    ):
        policy = getattr(self, 'text_policy', {})
        if policy:
            try:
                from . import pocket_text_policy
            except ImportError:
                import pocket_text_policy
            pieces = pocket_text_policy.chunks(text, policy, self._policy_tokenizer)
            if character_mode:
                try:
                    from .amharic_character_readings import after_preparation
                except ImportError:
                    from amharic_character_readings import after_preparation
                pieces = after_preparation(text, pieces, self, character_mode=True)
        else:
            pieces = [text]
        for piece in pieces:
            if cancel_check and cancel_check():
                break
            yield from self._stream_piece(piece, voice, target_buffer_sec, cancel_check,
                                          playback_speed, max_chunk_frames)

    def _stream_piece(self, text, voice, target_buffer_sec=None, cancel_check=None,
                      playback_speed=1.0, max_chunk_frames=4):
        del target_buffer_sec, playback_speed
        max_chunk_frames = max(1, min(4, int(max_chunk_frames)))
        prepared_voice = self.prepare_voice_state(voice)
        applied_temperature = float(self.temperature)
        applied_lsd_steps = int(self.lsd_steps)
        applied_eos_threshold = float(getattr(self,'fixed_eos_threshold',self.eos_threshold))
        # Four-frame decoder batches retain most of the C++ pipeline's speed
        # while bounding cancellation to one small decoder call.
        if self._dll.ptt_set_generation_options(
            self._handle,
            ctypes.c_float(applied_temperature),
            applied_lsd_steps,
            ctypes.c_float(applied_eos_threshold),
            getattr(self, 'eos_extra_frames', -1),
            1,
            max_chunk_frames,
            int(self.append_terminal_punctuation),
        ) != 0:
            raise RuntimeError("PocketTTS.cpp rejected generation settings")
        if isinstance(prepared_voice, PreparedPocketVoice):
            embeddings = prepared_voice.embedding
            stream = self._dll.ptt_stream_start_embedding_cached(
                self._handle,
                str(text).encode("utf-8"),
                embeddings.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                embeddings.shape[1],
                embeddings.shape[2],
                prepared_voice.cache_path.as_posix().encode("utf-8"),
            )
        else:
            raise ValueError("PocketTTS.cpp received an invalid prepared voice")
        if not stream:
            raise RuntimeError("PocketTTS.cpp could not start speech")
        started = time.perf_counter()
        total_samples = 0
        with self._stream_lock:
            self._active_stream = stream
        try:
            while True:
                if cancel_check and cancel_check():
                    self._dll.ptt_stream_cancel(stream)
                samples = ctypes.POINTER(ctypes.c_float)()
                length = ctypes.c_int()
                result = self._dll.ptt_stream_read(
                    stream, ctypes.byref(samples), ctypes.byref(length)
                )
                if result != 1:
                    break
                try:
                    chunk = np.ctypeslib.as_array(samples, shape=(length.value,)).copy()
                finally:
                    self._dll.ptt_free_audio(samples)
                total_samples += len(chunk)
                yield chunk
        finally:
            with self._stream_lock:
                if self._active_stream == stream:
                    self._active_stream = None
            self._dll.ptt_stream_end(stream)
            native_eos = (json.loads(self._trace_reader(self._handle))
                          if self._trace_reader is not None else None)
            elapsed = max(time.perf_counter() - started, 1e-6)
            duration = total_samples / float(self.sample_rate)
            self.last_stream_metrics = {
                "playback_speed": 1.0,
                "target_buffer_sec": 0.0,
                "minimum_buffer_sec": None,
                "low_buffer_events": 0,
                "production_factor": duration / elapsed,
                "decoded_audio_sec": duration,
                "generation_seconds": elapsed,
                "temperature": applied_temperature,
                "lsd_steps": applied_lsd_steps,
                "eos_threshold": applied_eos_threshold,
                "native_eos": native_eos,
            }
        if total_samples==0 and not (cancel_check and cancel_check()):
            try:
                from . import pocket_text_policy
            except ImportError:
                import pocket_text_policy
            # Surface a typed zero-PCM failure so the existing playback-turn
            # fallback can speak the prepared text. Never silently finish a
            # screen-reader utterance that produced nothing.
            raise pocket_text_policy.unsupported('Pocket produced no audio for this input')

    def cancel(self):
        with self._stream_lock:
            stream = self._active_stream
        if stream:
            self._dll.ptt_stream_cancel(stream)

    def close(self):
        self.cancel()
        with self._stream_lock:
            if self._handle:
                self._dll.ptt_destroy(self._handle)
                self._handle = None
        if self._dll_directory:
            self._dll_directory.close()
            self._dll_directory = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
