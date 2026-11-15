//! Port of `TTSModel` from `pocket_tts/models/tts_model.py`, on the streaming primitives of
//! xn-ptts: loading a config's weights, conditioning on a voice, and generating audio chunk by
//! chunk while a second thread decodes it.

use crate::config::{Config, FlowType, Origin};
use crate::defaults;
use crate::rng::NoiseRng;
use crate::text::{TextOptions, prepare_text_prompt, split_into_best_sentences};
use crate::tokenizer::{SharedTokenizer, Tokenizer};
use crate::weights::{SafetensorsFile, WeightFiles};
use anyhow::{Context, Result, bail};
use ptts::flow_lm::{FlowLMState, StepInput};
use ptts::transformer::{LayerAttentionState, StreamingMHAState, StreamingTransformerState};
use ptts::tts_model::{MimiEnc, TTSModel, TTSState};
#[cfg(test)]
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::TryRecvError;
use std::sync::{Arc, Mutex};
use std::time::Instant;
use xn::{BackendQ, Tensor, WithDTypeF};

/// The backends this binary runs on: the CPU, with f32 or int8 weights.
pub trait CpuBackend: BackendQ<B = xn::CpuDevice> {}
impl<Q: BackendQ<B = xn::CpuDevice>> CpuBackend for Q {}

const TOKENS_PER_SECOND_ESTIMATE: f64 = 3.0;
const GEN_SECONDS_PADDING: f64 = 2.0;
/// EOS is ignored on the first frames: before speech starts, the EOS logit of some voices can
/// cross the threshold, and a short text then ends before the word is spoken.
const MIN_FRAMES_BEFORE_EOS: usize = 6;
// Keep useful batching, but bound a single non-interruptible decode. Never wait
// to fill a batch: the first frame and any immediately available frames run now.
const MAX_DECODE_BATCH_FRAMES: usize = 2;
const MAX_QUEUED_LATENTS: usize = 4;

#[cfg(test)]
fn verify_conditioning_checkpoint(recorded: &str, path: &Path) -> Result<()> {
    if recorded.len() != 64 || !recorded.bytes().all(|c| c.is_ascii_hexdigit()) {
        bail!("converted conditioning has an invalid target checkpoint identity");
    }
    use std::io::Read;
    let mut file = std::fs::File::open(path)?;
    let mut digest = Sha256::new();
    let mut buffer = [0u8; 65536];
    loop {
        let length = file.read(&mut buffer)?;
        if length == 0 {
            break;
        }
        digest.update(&buffer[..length]);
    }
    let actual = format!("{:x}", digest.finalize());
    if !recorded.eq_ignore_ascii_case(&actual) {
        bail!("converted conditioning targets a different model checkpoint");
    }
    Ok(())
}

fn next_decode_batch<T>(
    rx: &std::sync::mpsc::Receiver<Option<T>>,
    stop: &AtomicBool,
) -> Option<(Vec<T>, bool)> {
    if stop.load(Ordering::Relaxed) {
        return None;
    }
    let first = rx.recv().ok()??;
    if stop.load(Ordering::Relaxed) {
        return None;
    }
    let mut batch = vec![first];
    let mut finished = false;
    while batch.len() < MAX_DECODE_BATCH_FRAMES {
        if stop.load(Ordering::Relaxed) {
            return None;
        }
        match rx.try_recv() {
            Ok(Some(latent)) => batch.push(latent),
            Ok(None) | Err(TryRecvError::Disconnected) => {
                finished = true;
                break;
            }
            Err(TryRecvError::Empty) => break,
        }
    }
    Some((batch, finished))
}

pub fn voice_cloning_unsupported() -> String {
    format!(
        "We could not download the weights for the model with voice cloning, but you're trying to use voice cloning. Without voice cloning, you can use our catalog of voices {:?}. If you want access to the model with voice cloning, go to https://huggingface.co/kyutai/pocket-tts and accept the terms, then make sure you're logged in locally with `uvx hf auth login`.",
        defaults::predefined_voice_names()
    )
}

/// What `load_model` takes besides the config.
#[derive(Debug, Clone)]
pub struct LoadOptions {
    pub temperature: Option<f32>,
    pub sampler_decode_steps: usize,
    pub noise_clamp: Option<f32>,
    /// The config's `default_eos_threshold` when `None`.
    pub eos_threshold: Option<f32>,
}

impl Default for LoadOptions {
    fn default() -> Self {
        Self {
            temperature: None,
            sampler_decode_steps: defaults::DEFAULT_SAMPLER_DECODE_STEPS,
            noise_clamp: None,
            eos_threshold: None,
        }
    }
}

/// The flow LM state after a voice prompt, which every generation starts from.
pub struct VoiceState<Q: CpuBackend> {
    transformer_state: StreamingTransformerState<Q::T, Q::B>,
}

impl<Q: CpuBackend> VoiceState<Q> {
    /// Positions the prompt fills.
    pub fn len(&self) -> usize {
        match self.transformer_state.layer_states.first() {
            Some(LayerAttentionState::FlowLm(state)) => state.current_end,
            _ => 0,
        }
    }

    /// Writes the state as the Python package's `export_model_state` does: per attention layer,
    /// `{module}/cache` of shape `[2, batch, time, kv_heads, dim]` and `{module}/offset`.
    fn export_with_metadata(
        &self,
        path: &Path,
        metadata: Option<HashMap<String, String>>,
    ) -> Result<()> {
        let mut tensors: Vec<(String, safetensors::Dtype, Vec<usize>, Vec<u8>)> = Vec::new();
        for (i, layer) in self.transformer_state.layer_states.iter().enumerate() {
            let LayerAttentionState::FlowLm(state) = layer else {
                bail!("layer {i} has no flow LM attention state")
            };
            let (b, _, h, d) = state.k_cache.dims4()?;
            let t = state.current_end;
            let mut bytes = Vec::with_capacity(2 * b * t * h * d * 4);
            for cache in [&state.k_cache, &state.v_cache] {
                let values = cache.narrow(1, 0..t)?.contiguous()?.to_vec()?;
                bytes.extend(values.iter().flat_map(|v| v.to_f32().to_le_bytes()));
            }
            let module = format!("transformer.layers.{i}.self_attn");
            tensors.push((
                format!("{module}/cache"),
                safetensors::Dtype::F32,
                vec![2, b, t, h, d],
                bytes,
            ));
            let offset: Vec<u8> = (0..b).flat_map(|_| (t as i64).to_le_bytes()).collect();
            tensors.push((
                format!("{module}/offset"),
                safetensors::Dtype::I64,
                vec![b],
                offset,
            ));
        }
        let views = tensors
            .iter()
            .map(|(name, dtype, shape, bytes)| {
                Ok((
                    name.clone(),
                    safetensors::tensor::TensorView::new(*dtype, shape.clone(), bytes)?,
                ))
            })
            .collect::<Result<Vec<_>, safetensors::SafeTensorError>>()?;
        safetensors::tensor::serialize_to_file(views, metadata, path)
            .with_context(|| format!("cannot write {}", path.display()))?;
        Ok(())
    }
}

pub struct TtsModel<Q: CpuBackend> {
    pub config: Config,
    pub origin: Origin,
    model: TTSModel<Q>,
    fast_decoder: Option<crate::fastdec::FastDecoder>,
    encoder: Option<MimiEnc<Q>>,
    tokenizer: Arc<Tokenizer>,
    text_options: TextOptions,
    has_voice_cloning: bool,
    rng: Mutex<NoiseRng>,
    generation_options: Mutex<(f32, f32)>,
    noise_clamp: Option<f32>,
    num_layers: usize,
    num_kv_heads: usize,
    head_dim: usize,
    model_fingerprint: String,
    bundle_sha256: Option<String>,
}

pub struct ResolvedVoice {
    pub path: PathBuf,
    pub identity: crate::voice_cache::Identity,
    directory: PathBuf,
    pub stamp: Option<String>,
    upload: bool,
}

impl<Q: CpuBackend> TtsModel<Q> {
    /// Non-sensitive diagnostics for the local worker's existing health check.
    pub fn runtime_health(&self) -> serde_json::Value {
        serde_json::json!({"status":"healthy",
            "decoder":if self.fast_decoder.is_some(){"fastdec"}else{"mimi"},
            "original_decoder_loaded":self.model.mimi.is_some(),
            "quantized":std::any::type_name::<Q>().contains("Q80F32")})
    }
    /// Port of `TTSModel.load_model`, for the config already read.
    pub fn load(config: Config, origin: Origin, options: &LoadOptions) -> Result<Self> {
        let mut weight_files = WeightFiles::default();
        let mut has_voice_cloning = true;
        if let Some(mimi_path) = config.mimi.weights_path.as_deref() {
            if config.flow_lm.weights_path.is_none() && config.weights_path.is_none() {
                bail!(
                    "If you specify mimi.weights_path you should specify flow_lm.weights_path or weights_path"
                )
            }
            log::info!("Loading Mimi weights from {mimi_path}");
            weight_files.mimi = Some(crate::download::download_if_necessary(mimi_path)?);
        }
        if let Some(weights_path) = config.weights_path.as_deref() {
            log::info!("Loading TTSModel weights from {weights_path}");
            let path = match crate::download::download_if_necessary(weights_path) {
                Ok(path) => path,
                Err(e) => {
                    let Some(fallback) = config.weights_path_without_voice_cloning.as_deref()
                    else {
                        return Err(e);
                    };
                    log::debug!("falling back to the weights without voice cloning: {e:#}");
                    has_voice_cloning = false;
                    crate::download::download_if_necessary(fallback)?
                }
            };
            weight_files.bundle = Some(path);
        } else if let Some(flow_lm_path) = config.flow_lm.weights_path.as_deref() {
            if weight_files.mimi.is_none() {
                bail!("flow_lm.weights_path needs mimi.weights_path, for the Mimi weights")
            }
            log::info!("Loading FlowLM weights from {flow_lm_path}");
            weight_files.flow_lm = Some(crate::download::download_if_necessary(flow_lm_path)?);
        } else {
            bail!("No weights_path specified for the TTSModel, the model would be uninitialized")
        }

        let lookup_table = &config.flow_lm.lookup_table;
        let tokenizer = Arc::new(Tokenizer::load(
            lookup_table.n_bins,
            &lookup_table.tokenizer_path,
            &lookup_table.tokenizer,
        )?);

        // The drifting and pointwise heads map the noise in one step, whatever the number of
        // steps asked.
        let decode_steps = match config.flow_type() {
            FlowType::Drifting | FlowType::Pointwise => 1,
            FlowType::Lsd | FlowType::FlowMatching => options.sampler_decode_steps,
        };
        if decode_steps == 0 {
            bail!("the number of sampler decode steps must be positive")
        }
        let eos_threshold = options
            .eos_threshold
            .unwrap_or(config.default_eos_threshold);
        let mut ptts_config = config.to_ptts(decode_steps, eos_threshold)?;
        let fast_decoder = config
            .fast_decoder
            .as_deref()
            .map(|path| crate::fastdec::FastDecoder::load(Path::new(path)))
            .transpose()?;
        ptts_config.skip_decoder = fast_decoder.is_some();
        let tokenizer_file =
            crate::download::download_if_necessary(&config.flow_lm.lookup_table.tokenizer_path)?;
        let mut identity_paths: Vec<&Path> = [
            &weight_files.bundle,
            &weight_files.flow_lm,
            &weight_files.mimi,
        ]
        .into_iter()
        .filter_map(|p| p.as_deref())
        .collect();
        identity_paths.push(&tokenizer_file);
        let file_hashes = identity_paths
            .iter()
            .map(|p| crate::voice_cache::hash_file(p))
            .collect::<Result<Vec<_>>>()?;
        let bundle_sha256 = if weight_files.bundle.is_some() {
            Some(file_hashes[0].clone())
        } else {
            None
        };
        let model_fingerprint = crate::voice_cache::hash_bytes(
            format!(
                "{}|{}|{:?}|{:?}|{:?}",
                crate::voice_cache::FORMAT,
                std::any::type_name::<Q>(),
                config.flow_lm,
                config.mimi,
                file_hashes
            )
            .as_bytes(),
        );
        let weights = crate::weights::load(&weight_files, ptts_config.skip_decoder)?;
        let model = TTSModel::<Q>::load(
            &weights.vb,
            Box::new(SharedTokenizer(tokenizer.clone())),
            &ptts_config,
            &HashMap::new(),
        )?;
        let has_encoder = weights.vb.contains("mimi.encoder.model.0.conv.weight")
            && weights.vb.contains(ptts::loader::SPEAKER_PROJ_WEIGHT);
        let encoder = if has_encoder {
            Some(MimiEnc::<Q>::load(&weights.vb, &ptts_config)?)
        } else {
            None
        };
        drop(weights);
        for (path, before) in identity_paths.iter().zip(&file_hashes) {
            if &crate::voice_cache::hash_file(path)? != before {
                bail!("Model assets changed while loading; reload the runtime");
            }
        }

        let temperature = options.temperature.unwrap_or(config.default_temperature);
        let transformer = &config.flow_lm.transformer;
        Ok(Self {
            num_layers: transformer.num_layers,
            num_kv_heads: transformer.num_kv_heads(),
            head_dim: transformer.head_dim(),
            text_options: TextOptions::from_config(&config),
            rng: Mutex::new(NoiseRng::new(temperature, options.noise_clamp)?),
            generation_options: Mutex::new((temperature, eos_threshold)),
            noise_clamp: options.noise_clamp,
            config,
            origin,
            model,
            fast_decoder,
            encoder,
            tokenizer,
            has_voice_cloning,
            model_fingerprint,
            bundle_sha256,
        })
    }

    pub fn sample_rate(&self) -> usize {
        self.config.mimi.sample_rate
    }

    /// Called only under the server's generation lock; prepared speakers stay warm.
    pub fn set_generation_options(&self, temperature: Option<f32>, eos: Option<f32>) -> Result<()> {
        if temperature.is_some_and(|v| !v.is_finite() || !(0.0..=2.0).contains(&v))
            || eos.is_some_and(|v| !v.is_finite() || !(-10.0..=0.0).contains(&v))
        {
            bail!("invalid temperature or EOS threshold");
        }
        let mut options = self
            .generation_options
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        if let Some(value) = temperature {
            if value != options.0 {
                *self.rng.lock().unwrap_or_else(|e| e.into_inner()) =
                    NoiseRng::new(value, self.noise_clamp)?;
                options.0 = value;
            }
        }
        if let Some(value) = eos {
            options.1 = value;
        }
        Ok(())
    }

    pub fn export_voice_state(&self, voice: &VoiceState<Q>, path: &Path) -> Result<()> {
        voice.export_with_metadata(
            path,
            Some(HashMap::from([(
                "speaker_model_fingerprint".into(),
                self.model_fingerprint.clone(),
            )])),
        )
    }

    pub fn resolve_voice(
        &self,
        source: &str,
        truncate: bool,
        upload: bool,
    ) -> Result<ResolvedVoice> {
        let source = if defaults::is_predefined_voice(source) {
            let Origin::Language(language) = &self.origin else {
                bail!("Predefined speaker needs a language-associated config");
            };
            defaults::get_predefined_voice(language, source)
        } else {
            source.to_string()
        };
        let path = crate::download::download_if_necessary(&source)?;
        // A trusted file-change stamp can reuse a content-verified resident
        // state; unsupported volumes and every miss still require full hashing.
        let stamp = crate::voice_cache::change_stamp(&path)?;
        let digest = String::new();
        let kind = if is_safetensors_source(&source) {
            "state"
        } else {
            "audio"
        };
        let owner = if upload {
            format!("upload|{kind}|{digest}")
        } else {
            path.canonicalize()?.to_string_lossy().into_owned()
        };
        let identity = crate::voice_cache::Identity::new(
            &self.model_fingerprint,
            &digest,
            kind,
            truncate,
            &crate::voice_cache::hash_bytes(owner.as_bytes()),
        );
        let directory = std::env::var_os("POCKET_VOICE_CACHE_DIR")
            .map(PathBuf::from)
            .unwrap_or_else(|| {
                let parent = if upload {
                    std::env::temp_dir()
                } else {
                    path.parent().unwrap_or(Path::new(".")).to_path_buf()
                };
                parent.join(".sonata-pocket-rust-kv")
            });
        Ok(ResolvedVoice {
            path,
            identity,
            directory,
            stamp,
            upload,
        })
    }

    pub fn fingerprint_voice_source(&self, source: &mut ResolvedVoice) -> Result<()> {
        let digest = crate::voice_cache::hash_file(&source.path)?;
        if crate::voice_cache::change_stamp(&source.path)? != source.stamp {
            bail!("Speaker changed while fingerprinting; retry");
        }
        let owner = if source.upload {
            crate::voice_cache::hash_bytes(
                format!("upload|{}|{digest}", source.identity.kind).as_bytes(),
            )
        } else {
            source.identity.owner.clone()
        };
        source.identity = crate::voice_cache::Identity::new(
            &self.model_fingerprint,
            &digest,
            &source.identity.kind,
            source.identity.truncate,
            &owner,
        );
        Ok(())
    }

    pub fn prepare_cached_voice(&self, source: &ResolvedVoice) -> Result<VoiceState<Q>> {
        let path = source.identity.disk_path(&source.directory);
        let cached = (|| -> Result<VoiceState<Q>> {
            let file = SafetensorsFile::open(&path)?;
            if !source.identity.matches(&file.metadata) {
                bail!("Stale speaker fingerprint");
            }
            self.import_state(&path)
        })();
        if let Ok(voice) = cached {
            if crate::voice_cache::hash_file(&source.path)? != source.identity.source {
                bail!("Speaker source changed while restoring cache; retry");
            }
            log::info!(
                "SPEAKER_CACHE {{\"event\":\"disk_hit\",\"key\":\"{}\"}}",
                source.identity.key
            );
            return Ok(voice);
        }
        // A stale/corrupt companion can be rebuilt only from the real source.
        // A missing/incompatible source remains an error, never a substitution.
        let voice = self
            .get_state_for_audio_prompt(&source.path.to_string_lossy(), source.identity.truncate)?;
        if crate::voice_cache::hash_file(&source.path)? != source.identity.source {
            bail!("Speaker source changed while preparing cache; retry");
        }
        let write = (|| -> Result<()> {
            std::fs::create_dir_all(&source.directory)?;
            // canonicalize supplies Windows' extended-length path prefix to
            // tempfile's atomic rename as well as to the ordinary file writer.
            let directory = source.directory.canonicalize()?;
            let target = directory.join(path.file_name().context("Cache path has no filename")?);
            let temp = tempfile::NamedTempFile::new_in(&directory)?;
            let mut metadata = source.identity.metadata();
            metadata.insert(
                "speaker_model_fingerprint".into(),
                self.model_fingerprint.clone(),
            );
            voice.export_with_metadata(temp.path(), Some(metadata))?;
            temp.as_file().sync_all()?;
            temp.persist(&target).map_err(|e| e.error)?;
            Ok(())
        })();
        if let Err(error) = write {
            // Like the native C path, unavailable disk storage must not prevent
            // an otherwise valid prepared speaker from speaking in this session.
            log::warn!("Speaker disk cache unavailable: {error:#}");
        }
        log::info!(
            "SPEAKER_CACHE {{\"event\":\"prepared\",\"key\":\"{}\"}}",
            source.identity.key
        );
        Ok(voice)
    }

    /// Port of `get_state_for_audio_prompt`: `source` is a predefined voice name, an audio file
    /// or a `.safetensors` state, as a local path, an `http(s)://` URL or an `hf://` path.
    /// `truncate` keeps the first 30 seconds of an audio file.
    pub fn get_state_for_audio_prompt(
        &self,
        source: &str,
        truncate: bool,
    ) -> Result<VoiceState<Q>> {
        if is_safetensors_source(source) {
            let path = crate::download::download_if_necessary(source)?;
            return self.import_state(&path);
        }
        if defaults::is_predefined_voice(source) {
            let Origin::Language(language) = &self.origin else {
                bail!(
                    "Cannot use predefined voices when the model is not loaded from a config associated with a language.Here the origin is {}",
                    self.origin.display_path()
                )
            };
            let voice = defaults::get_predefined_voice(language, source);
            let path = crate::download::download_if_necessary(&voice)?;
            return self.import_state(&path);
        }
        if !self.has_voice_cloning || self.encoder.is_none() {
            bail!(voice_cloning_unsupported())
        }

        let path = crate::download::download_if_necessary(source)?;
        let (mut audio, sample_rate) = crate::audio::audio_read(&path)?;
        if truncate {
            let max_samples = 30 * sample_rate as usize;
            if audio.len() > max_samples {
                audio.truncate(max_samples);
                log::info!("Audio truncated to first 30 seconds ({max_samples} samples)");
            }
        }
        let audio = ptts::audio::resample(audio, sample_rate as usize, self.sample_rate())?;
        let audio = crate::audio::end_on_pause(&audio, self.sample_rate());
        self.state_for_audio(&audio)
    }

    /// Encodes mono audio at the model's sample rate and prompts the flow LM with it.
    fn state_for_audio(&self, audio: &[f32]) -> Result<VoiceState<Q>> {
        let encoder = self
            .encoder
            .as_ref()
            .with_context(voice_cloning_unsupported)?;
        let start = Instant::now();
        let data = audio.iter().map(|&v| Q::T::from_f32(v)).collect();
        let audio = Tensor::from_vec(data, (1, 1, audio.len()), self.model.device())?;
        let conditioning = encoder.encode_audio(&audio)?;
        log::info!(
            "Encoding audio prompt took {} ms",
            start.elapsed().as_millis()
        );

        self.state_for_conditioning(&conditioning)
    }

    fn state_for_conditioning(&self, conditioning: &Tensor<Q::T, Q::B>) -> Result<VoiceState<Q>> {
        let (batch, frames, width) = conditioning.dims3()?;
        if batch != 1 || frames == 0 || width != self.config.flow_lm.transformer.d_model {
            bail!("speaker conditioning has incompatible dimensions");
        }
        let start = Instant::now();
        let mut state = self
            .model
            .init_flow_lm_state(1, self.model.voice_prompt_len(frames))?;
        self.model.prompt_audio(&mut state, conditioning)?;
        log::info!("Prompting audio took {} ms", start.elapsed().as_millis());
        let voice = VoiceState {
            transformer_state: state.flow_lm_state.transformer_state,
        };
        let kv_dim = self.num_kv_heads * self.head_dim;
        let size = 2 * self.num_layers * voice.len() * kv_dim * std::mem::size_of::<f32>();
        log::info!(
            "Size of the model state for audio prompt: {} MB",
            size / 1_000_000
        );
        Ok(voice)
    }

    /// Reads a state written by `export-voice`, from this binary or the Python package.
    fn import_state(&self, path: &Path) -> Result<VoiceState<Q>> {
        let file = SafetensorsFile::open(path)?;
        if let Some(recorded) = file.metadata.get("speaker_model_fingerprint") {
            if recorded != &self.model_fingerprint {
                bail!("Speaker state targets a different model/runtime fingerprint");
            }
        }
        // A converted bank is not a KV cache and must be prompted through this
        // checkpoint. Fail closed on a wrong checkpoint, shape or mixed format.
        if file.tensors.contains_key("emb") {
            if file.tensors.len() != 1 {
                bail!("converted conditioning must contain only the emb tensor");
            }
            let recorded = file
                .metadata
                .get("target_model_sha256")
                .context("converted conditioning has no target checkpoint identity")?;
            let loaded = self
                .bundle_sha256
                .as_deref()
                .context("Converted conditioning needs a known loaded checkpoint")?;
            if !recorded.eq_ignore_ascii_case(loaded) {
                bail!("converted conditioning targets a different model checkpoint");
            }
            let (data, shape) = file.read_f32("emb")?;
            if shape.len() != 3 || data.iter().any(|v| !v.is_finite()) {
                bail!("converted conditioning must be a finite three-dimensional tensor");
            }
            let conditioning =
                Tensor::from_vec(data, (shape[0], shape[1], shape[2]), self.model.device())?
                    .to::<Q::T>()?;
            return self.state_for_conditioning(&conditioning);
        }
        let dim_per_head = self.head_dim;
        let mut layer_states = Vec::with_capacity(self.num_layers);
        for i in 0..self.num_layers {
            let module = format!("transformer.layers.{i}.self_attn");
            let cache_name = format!("{module}/cache");
            if !file.tensors.contains_key(&cache_name) {
                bail!(
                    "{} is not a voice state of this model: it has no {cache_name}",
                    path.display()
                )
            }
            let (cache, shape) = file.read_f32(&cache_name)?;
            if cache.iter().any(|v| !v.is_finite()) {
                bail!("Nonfinite speaker cache");
            }
            let [2, b, capacity, h, d] = shape[..] else {
                bail!("{cache_name} has shape {shape:?}, expected [2, batch, time, heads, dim]")
            };
            if b != 1 || h != self.num_kv_heads || d != dim_per_head {
                bail!(
                    "{cache_name} has shape {shape:?}, this model needs [2, 1, _, {}, {dim_per_head}]",
                    self.num_kv_heads
                )
            }
            // States written before the offset was stored hold the position in the length of
            // `current_end`.
            let offset_name = format!("{module}/offset");
            let current_end_name = format!("{module}/current_end");
            let used = if file.tensors.contains_key(&offset_name) {
                file.read_i64(&offset_name)?.first().copied().unwrap_or(0) as usize
            } else if let Some(info) = file.tensors.get(&current_end_name) {
                info.shape.first().copied().unwrap_or(0)
            } else {
                capacity
            };
            if used > capacity {
                bail!("{offset_name} is {used}, past the {capacity} cached positions")
            }
            if used == 0 {
                bail!("Empty speaker cache");
            }
            if let Some(LayerAttentionState::FlowLm(first)) = layer_states.first() {
                if first.current_end != used {
                    bail!("Inconsistent speaker cache positions");
                }
            }
            let per_position = h * d;
            let plane = capacity * per_position;
            let take = |start: usize| -> Result<Tensor<Q::T, Q::B>> {
                let data = cache[start..start + used * per_position]
                    .iter()
                    .map(|&v| Q::T::from_f32(v))
                    .collect();
                Ok(Tensor::from_vec(
                    data,
                    (1, used, h, d),
                    self.model.device(),
                )?)
            };
            layer_states.push(LayerAttentionState::FlowLm(StreamingMHAState {
                k_cache: take(0)?,
                v_cache: take(plane)?,
                current_end: used,
            }));
        }
        Ok(VoiceState {
            transformer_state: StreamingTransformerState { layer_states },
        })
    }

    fn estimate_max_gen_len(&self, token_count: usize) -> usize {
        let gen_len_sec = token_count as f64 / TOKENS_PER_SECOND_ESTIMATE + GEN_SECONDS_PADDING;
        (gen_len_sec * self.config.mimi.frame_rate).ceil() as usize
    }

    /// Port of `generate_audio_stream`: splits the text into chunks and generates them one after
    /// the other from the voice state, calling `on_chunk` with the audio as it is decoded.
    /// Setting `stop` ends the generation early.
    pub fn generate_audio_stream(
        &self,
        voice: &VoiceState<Q>,
        text_to_generate: &str,
        max_tokens: usize,
        frames_after_eos: Option<usize>,
        stop: &AtomicBool,
        on_chunk: &mut (dyn FnMut(&[f32]) -> Result<()> + Send),
    ) -> Result<()> {
        let frames_after_eos = frames_after_eos.or(self.config.model_recommended_frames_after_eos);
        let trace = crate::startup_trace::current();
        crate::startup_trace::mark(&trace, "model_enter");
        // This is a very simplistic way of handling long texts, as in the Python package.
        let chunks = split_into_best_sentences(
            self.tokenizer.as_ref(),
            text_to_generate,
            max_tokens,
            &self.text_options,
        )?;
        crate::startup_trace::mark(&trace, "split_ready");
        for (chunk_index, chunk) in chunks.into_iter().enumerate() {
            if let Some(t) = &trace {
                t.update("current_chunk", chunk_index as f64);
            }
            if stop.load(Ordering::Relaxed) {
                break;
            }
            let (text, frames_after_eos_guess) = prepare_text_prompt(&chunk, &self.text_options)?;
            let frames = frames_after_eos.unwrap_or(frames_after_eos_guess + 2);
            self.generate_short_text(voice, &text, frames, stop, on_chunk)?;
        }
        Ok(())
    }

    fn generate_short_text(
        &self,
        voice: &VoiceState<Q>,
        text: &str,
        frames_after_eos: usize,
        stop: &AtomicBool,
        on_chunk: &mut (dyn FnMut(&[f32]) -> Result<()> + Send),
    ) -> Result<()> {
        let trace = crate::startup_trace::current();
        crate::startup_trace::mark(&trace, "short_enter");
        let tokens = self.tokenizer.encode(text)?;
        crate::startup_trace::mark(&trace, "tokens_ready");
        let max_gen_len = self.estimate_max_gen_len(tokens.len());
        // Explicit opt-in only: diagnostic text must never enter normal logs.
        if std::env::var("POCKET_TEST_TEXT_TRACE").as_deref() == Ok("1") {
            eprintln!(
                "INPUT_TRACE {}",
                serde_json::json!({
                    "request_id": trace.as_ref().map_or(0, |t| t.id),
                    "text": text, "tokens": tokens.len(),
                    "frames_after_eos": frames_after_eos, "max_generation_frames": max_gen_len,
                })
            );
        }
        let seq_budget = voice.len() + tokens.len() + max_gen_len;
        let transformer_state = voice.transformer_state.with_seq_budget(seq_budget)?;
        crate::startup_trace::mark(&trace, "state_ready");
        let mut state = TTSState {
            flow_lm_state: FlowLMState {
                transformer_state,
                conditions: None,
            },
        };

        let t_generating = Instant::now();
        let start = Instant::now();
        self.model.prompt_text(&mut state, &tokens)?;
        crate::startup_trace::mark(&trace, "prompt_ready");
        log::info!("Prompting text took {} ms", start.elapsed().as_millis());

        let sample_rate = self.sample_rate();
        let (latent_tx, latent_rx) =
            std::sync::mpsc::sync_channel::<Option<Tensor<Q::T, Q::B>>>(MAX_QUEUED_LATENTS);
        // Diagnostic-only, default off: give the first decoded frame CPU time
        // before producing more latents. Subsequent frames use bounded batching.
        let first_barrier = std::env::var("POCKET_FIRST_FRAME_BARRIER").as_deref() == Ok("1");
        let (first_tx, first_rx) = std::sync::mpsc::sync_channel::<()>(0);
        let (generated, decoded) = std::thread::scope(|s| {
            let decode_trace = trace.clone();
            let decoder = s.spawn(move || {
                crate::startup_trace::set(decode_trace);
                let result = self.decode_worker(
                    latent_rx,
                    on_chunk,
                    first_barrier.then_some(first_tx),
                    stop,
                );
                crate::startup_trace::set(None);
                result
            });
            let generated = self.autoregressive_generation(
                &mut state,
                max_gen_len,
                frames_after_eos,
                &latent_tx,
                stop,
                first_barrier.then_some(&first_rx),
            );
            if let Some(t) = &trace {
                t.stamp("producer_finished");
            }
            // Closes the stream, also on error, so that the decoder finishes.
            let _ = latent_tx.send(None);
            let decoded = decoder
                .join()
                .unwrap_or_else(|_| Err(anyhow::anyhow!("the decoder panicked")));
            if let Some(t) = &trace {
                t.stamp("decoder_joined");
            }
            (generated, decoded)
        });
        generated?;
        let total_samples = decoded?;

        let audio_ms = total_samples * 1000 / sample_rate;
        let generation_ms = t_generating.elapsed().as_millis().max(1) as usize;
        log::info!(
            "Generated: {audio_ms} ms of audio in {generation_ms} ms so {:.2}x faster than real-time",
            audio_ms as f64 / generation_ms as f64
        );
        Ok(())
    }

    fn autoregressive_generation(
        &self,
        state: &mut TTSState<Q>,
        max_gen_len: usize,
        frames_after_eos: usize,
        latent_tx: &std::sync::mpsc::SyncSender<Option<Tensor<Q::T, Q::B>>>,
        stop: &AtomicBool,
        first_frame_ack: Option<&std::sync::mpsc::Receiver<()>>,
    ) -> Result<()> {
        let trace = crate::startup_trace::current();
        let mut previous: Option<Tensor<Q::T, Q::B>> = None;
        let mut eos_step = None;
        let mut step_times = Vec::new();
        let mut reached_max_len = true;
        let mut steps_run = 0;
        for generation_step in 0..max_gen_len {
            if stop.load(Ordering::Relaxed) {
                crate::startup_trace::mark(&trace, "producer_observed_stop");
                reached_max_len = false;
                break;
            }
            let start = Instant::now();
            let input = match &previous {
                None => StepInput::Bos { batch: 1 },
                Some(latent) => StepInput::Latent(latent),
            };
            let (latent, is_eos) = {
                let mut rng = self.rng.lock().unwrap_or_else(|e| e.into_inner());
                if let Some(t) = &trace {
                    t.stamp("active_generate_start");
                }
                let (latent, logit) = self.model.generate_step_parts(state, input, &mut *rng)?;
                let threshold = self
                    .generation_options
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .1;
                let eos = ptts::flow_lm::FlowLM::<Q>::eos_from_logit(&logit.to_vec()?, threshold);
                (latent, eos)
            };
            steps_run = generation_step + 1;
            if let Some(t) = &trace {
                t.stamp("active_generate_end");
                t.update("latents_produced_total", (generation_step + 1) as f64);
            }
            if stop.load(Ordering::Relaxed) {
                crate::startup_trace::mark(&trace, "producer_observed_stop");
                reached_max_len = false;
                break;
            }
            if generation_step == 0 {
                crate::startup_trace::mark(&trace, "first_latent_ready");
            }
            if is_eos && eos_step.is_none() && generation_step >= MIN_FRAMES_BEFORE_EOS {
                eos_step = Some(generation_step);
            }
            if eos_step.is_some_and(|eos_step| generation_step >= eos_step + frames_after_eos) {
                reached_max_len = false;
                break;
            }
            // A closed channel means the decoder stopped on an error, which it reports.
            if latent_tx.send(Some(latent.clone())).is_err() {
                crate::startup_trace::mark(&trace, "latent_send_failed");
                reached_max_len = false;
                break;
            }
            if generation_step == 0 {
                if let Some(ack) = first_frame_ack {
                    ack.recv().map_err(|_| {
                        anyhow::anyhow!("decoder ended before first-frame acknowledgment")
                    })?;
                }
            }
            previous = Some(latent);
            step_times.push(start.elapsed().as_millis());
        }
        if std::env::var("POCKET_TEST_TEXT_TRACE").as_deref() == Ok("1") {
            eprintln!(
                "GENERATION_TRACE {}",
                serde_json::json!({
                    "request_id": trace.as_ref().map_or(0, |t| t.id),
                    "steps_run": steps_run, "emitted_frames": step_times.len(),
                    "first_eos_step": eos_step, "frames_after_eos": frames_after_eos,
                    "max_generation_frames": max_gen_len,
                    "stop_requested": stop.load(Ordering::Relaxed),
                    "termination": if stop.load(Ordering::Relaxed) { "cancelled" }
                        else if reached_max_len { "length_limit" }
                        else if eos_step.is_some_and(|eos| steps_run > eos + frames_after_eos) { "eos" }
                        else { "decoder_closed" },
                })
            );
        }
        if reached_max_len {
            if std::env::var("KPOCKET_TTS_ERROR_WITHOUT_EOS").is_ok_and(|v| v == "1") {
                bail!("Generation reached maximum length without EOS!")
            }
            log::warn!(
                "Maximum generation length reached without EOS, this very often indicates an error."
            );
        }
        if !step_times.is_empty() {
            let mean = step_times.iter().sum::<u128>() / step_times.len() as u128;
            log::info!("Average generation step time: {mean} ms");
        }
        Ok(())
    }

    /// Decodes available latents in bounded batches, and hands the audio
    /// to `on_chunk`. Returns the number of samples decoded.
    fn decode_worker(
        &self,
        latent_rx: std::sync::mpsc::Receiver<Option<Tensor<Q::T, Q::B>>>,
        on_chunk: &mut (dyn FnMut(&[f32]) -> Result<()> + Send),
        mut first_frame_ack: Option<std::sync::mpsc::SyncSender<()>>,
        stop: &AtomicBool,
    ) -> Result<usize> {
        let trace = crate::startup_trace::current();
        crate::startup_trace::mark(&trace, "decoder_started");
        if stop.load(Ordering::Relaxed) {
            crate::startup_trace::mark(&trace, "decoder_observed_stop");
            return Ok(0);
        }
        let mut fast_state = crate::fastdec::State::new();
        let mut mimi_state = if self.fast_decoder.is_none() {
            Some(self.model.init_mimi_state(1)?)
        } else {
            None
        };
        crate::startup_trace::mark(&trace, "decoder_state_ready");
        // A fresh Mimi decoder state puts a small step in its first samples, heard as a click at
        // the start of every chunk: fade the first 5 ms in.
        let fade_len = self.sample_rate() / 200;
        let mut fade_in = true;
        let mut total = 0;
        while let Some((latents, finished)) = next_decode_batch(&latent_rx, stop) {
            if total == 0 {
                crate::startup_trace::mark(&trace, "first_latent_received");
            }
            let refs: Vec<&Tensor<Q::T, Q::B>> = latents.iter().collect();
            let batch = Tensor::cat(&refs, 1)?;
            if stop.load(Ordering::Relaxed) {
                break;
            }
            if let Some(t) = &trace {
                t.stamp("active_decode_start");
                t.update("active_decode_frames", latents.len() as f64);
            }
            if total == 0 {
                crate::startup_trace::mark(&trace, "first_decode_start");
                if let Some(t) = &trace {
                    t.value("first_batch_frames", latents.len() as f64);
                }
            }
            let audio = match &self.fast_decoder {
                Some(decoder) => decoder.decode(&batch.to()?, &mut fast_state)?,
                None => self
                    .model
                    .decode_latent(&batch, mimi_state.as_mut().unwrap())?,
            };
            if let Some(t) = &trace {
                t.stamp("active_decode_end");
            }
            if stop.load(Ordering::Relaxed) {
                break;
            }
            let mut pcm = audio.to_vec()?;
            if total == 0 {
                crate::startup_trace::mark(&trace, "first_pcm_ready");
            }
            if fade_in {
                let n = fade_len.min(pcm.len());
                for (i, sample) in pcm[..n].iter_mut().enumerate() {
                    *sample *= if fade_len > 1 {
                        i as f32 / (fade_len - 1) as f32
                    } else {
                        0.0
                    };
                }
                fade_in = false;
            }
            total += pcm.len();
            if let Err(error) = on_chunk(&pcm) {
                crate::startup_trace::mark(&trace, "decoder_callback_failed");
                return Err(error);
            }
            if let Some(ack) = first_frame_ack.take() {
                let _ = ack.send(());
            }
            if finished {
                break;
            }
        }
        if stop.load(Ordering::Relaxed) {
            crate::startup_trace::mark(&trace, "decoder_observed_stop");
        }
        Ok(total)
    }
}

/// Whether a voice source names a `.safetensors` state rather than audio.
pub fn is_safetensors_source(source: &str) -> bool {
    let path = if source.starts_with("http://") || source.starts_with("https://") {
        let rest = source.split(['?', '#']).next().unwrap_or(source);
        rest.splitn(4, '/').nth(3).unwrap_or("").to_string()
    } else if source.starts_with("hf://") {
        source
            .rsplit_once('@')
            .map_or(source, |(path, _)| path)
            .to_string()
    } else {
        source.to_string()
    };
    path.ends_with(".safetensors")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn converted_conditioning_requires_the_exact_checkpoint() {
        use std::io::Write;
        let mut file = tempfile::NamedTempFile::new().unwrap();
        file.write_all(b"test checkpoint").unwrap();
        let matching = format!("{:x}", Sha256::digest(b"test checkpoint"));
        assert!(verify_conditioning_checkpoint(&matching, file.path()).is_ok());
        assert!(verify_conditioning_checkpoint(&"0".repeat(64), file.path()).is_err());
        assert!(verify_conditioning_checkpoint("missing", file.path()).is_err());
    }

    #[test]
    fn decode_batches_are_bounded_and_keep_order() {
        let (tx, rx) = std::sync::mpsc::channel();
        for value in 0..7 {
            tx.send(Some(value)).unwrap();
        }
        tx.send(None).unwrap();
        let stop = AtomicBool::new(false);
        let mut output = Vec::new();
        while let Some((batch, finished)) = next_decode_batch(&rx, &stop) {
            assert!(batch.len() <= MAX_DECODE_BATCH_FRAMES);
            output.extend(batch);
            if finished {
                break;
            }
        }
        assert_eq!(output, (0..7).collect::<Vec<_>>());
    }

    #[test]
    fn cancelled_decoder_does_not_drain_queued_latents() {
        let (tx, rx) = std::sync::mpsc::channel();
        tx.send(Some(123)).unwrap();
        let stop = AtomicBool::new(true);
        assert!(next_decode_batch(&rx, &stop).is_none());
        assert_eq!(rx.try_recv().unwrap(), Some(123));
    }

    #[test]
    fn partial_decode_batch_never_waits_for_more_latents() {
        let (tx, rx) = std::sync::mpsc::channel();
        tx.send(Some(123)).unwrap();
        assert_eq!(
            next_decode_batch(&rx, &AtomicBool::new(false)),
            Some((vec![123], false))
        );
        drop(tx);
        assert!(next_decode_batch(&rx, &AtomicBool::new(false)).is_none());
    }

    #[test]
    fn safetensors_sources_are_recognized() {
        assert!(is_safetensors_source("voice.safetensors"));
        assert!(is_safetensors_source(
            "https://example.com/v.safetensors?download=1"
        ));
        assert!(is_safetensors_source("hf://a/b/v.safetensors@main"));
        assert!(!is_safetensors_source("hf://a/b/v.wav"));
        assert!(!is_safetensors_source("alba"));
    }
}
