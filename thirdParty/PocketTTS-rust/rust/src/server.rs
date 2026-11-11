//! Port of the FastAPI app of `pocket_tts/main.py`: the web page, `/health` and `/tts`, which
//! streams a WAV as it is generated.

// The errors are HTTP responses, built once per failed request.
#![allow(clippy::result_large_err)]

use crate::model::CpuBackend;
use crate::model::{TtsModel, VoiceState};
use anyhow::Result;
use axum::Router;
use axum::body::{Body, Bytes};
use axum::extract::{FromRequest, Multipart, Request, State};
use axum::http::{HeaderMap, HeaderValue, StatusCode, header};
use axum::response::{Html, IntoResponse, Response};
use axum::routing::{get, post};
use axum::serve::ListenerExt;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

struct App<Q: CpuBackend> {
    model: TtsModel<Q>,
    default_voice: String,
    voice_cache: Mutex<crate::voice_cache::Speakers<VoiceState<Q>>>,
    allow_local_voices: bool,
    /// Generations run one at a time, as with the Python server.
    generation: Mutex<()>,
}

type Shared<Q> = Arc<App<Q>>;

pub async fn serve<Q: CpuBackend>(
    model: TtsModel<Q>,
    default_voice: String,
    host: &str,
    port: u16,
    allow_local_voices: bool,
) -> Result<()>
where
    TtsModel<Q>: Send + Sync,
    VoiceState<Q>: Send + Sync,
{
    if allow_local_voices && !local_voice_host_allowed(host) {
        anyhow::bail!("--allow-local-voices requires a loopback-only listener");
    }
    let app: Shared<Q> = Arc::new(App {
        model,
        default_voice,
        voice_cache: Mutex::new(crate::voice_cache::Speakers::default()),
        allow_local_voices,
        generation: Mutex::new(()),
    });
    // Fail startup for an invalid default, but count it in the same four slots.
    // It is not pinned as a fifth state and will be revalidated on each request.
    cached_voice(&app, &app.default_voice, false, false)?;
    let cors = tower_http::cors::CorsLayer::new()
        .allow_origin(
            [
                "http://localhost:3000",
                "https://pod1-10007.internal.kyutai.org",
                "https://kyutai.org",
            ]
            .map(HeaderValue::from_static),
        )
        .allow_credentials(true)
        .allow_methods(tower_http::cors::AllowMethods::mirror_request())
        .allow_headers(tower_http::cors::AllowHeaders::mirror_request());
    let router = Router::new()
        .route("/", get(root::<Q>))
        .route("/health", get(health::<Q>))
        .route("/tts", post(text_to_speech::<Q>))
        .route("/prepare", post(prepare_voice::<Q>))
        .layer(cors)
        .with_state(app);

    let listener = tokio::net::TcpListener::bind((host, port)).await?;
    log::info!("Started server process [{}]", std::process::id());
    let address = listener.local_addr()?;
    let shown = if address.ip().is_loopback() && host == "localhost" {
        format!("http://localhost:{}", address.port())
    } else {
        format!("http://{address}")
    };
    log::info!("Server running on {shown} (Press CTRL+C to quit)");
    let no_delay = std::env::var("POCKET_TEST_TCP_NODELAY").as_deref() == Ok("1");
    let listener = listener.tap_io(move |stream| {
        if no_delay {
            if let Err(error) = stream.set_nodelay(true) {
                log::warn!("Diagnostic TCP_NODELAY failed: {error}");
            }
        }
    });
    axum::serve(listener, router)
        .with_graceful_shutdown(async {
            let _ = tokio::signal::ctrl_c().await;
            log::info!("Shutting down");
        })
        .await?;
    Ok(())
}

async fn root<Q: CpuBackend>(State(app): State<Shared<Q>>) -> Html<String>
where
    TtsModel<Q>: Send + Sync,
    VoiceState<Q>: Send + Sync,
{
    let origin = app.model.origin.display_path();
    let text = crate::defaults::get_default_text_for_language(Some(&origin));
    Html(crate::config::INDEX_HTML.replace("DEFAULT_TEXT_PROMPT", text))
}

async fn health<Q: CpuBackend>(State(app): State<Shared<Q>>) -> impl IntoResponse
where
    TtsModel<Q>: Send + Sync,
    VoiceState<Q>: Send + Sync,
{
    axum::Json(app.model.runtime_health())
}

fn http_error(status: StatusCode, detail: impl Into<String>) -> Response {
    (
        status,
        axum::Json(serde_json::json!({ "detail": detail.into() })),
    )
        .into_response()
}

/// The form fields of `/tts`, sent as multipart (as the web page does) or urlencoded.
#[derive(Default)]
struct TtsForm {
    text: Option<String>,
    voice_url: Option<String>,
    voice_path: Option<String>,
    voice_wav: Option<(Option<String>, Bytes)>,
    temperature: Option<f32>,
    eos_threshold: Option<f32>,
    max_tokens: Option<usize>,
}

async fn read_form(request: Request) -> Result<TtsForm, Response> {
    let content_type = request
        .headers()
        .get(header::CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("")
        .to_string();
    let mut form = TtsForm::default();
    if content_type.starts_with("multipart/form-data") {
        let mut multipart = Multipart::from_request(request, &())
            .await
            .map_err(|e| http_error(StatusCode::BAD_REQUEST, e.body_text()))?;
        while let Some(field) = multipart
            .next_field()
            .await
            .map_err(|e| http_error(StatusCode::BAD_REQUEST, e.body_text()))?
        {
            let name = field.name().unwrap_or("").to_string();
            let file_name = field.file_name().map(str::to_string);
            let data = field
                .bytes()
                .await
                .map_err(|e| http_error(StatusCode::BAD_REQUEST, e.body_text()))?;
            match name.as_str() {
                "text" => form.text = Some(String::from_utf8_lossy(&data).into_owned()),
                "voice_url" => form.voice_url = Some(String::from_utf8_lossy(&data).into_owned()),
                "voice_path" => form.voice_path = Some(String::from_utf8_lossy(&data).into_owned()),
                "voice_wav" => form.voice_wav = Some((file_name, data)),
                "temperature" => {
                    form.temperature = Some(parse_number(&String::from_utf8_lossy(&data))?)
                }
                "eos_threshold" => {
                    form.eos_threshold = Some(parse_number(&String::from_utf8_lossy(&data))?)
                }
                "max_tokens" => {
                    form.max_tokens = Some(parse_number(&String::from_utf8_lossy(&data))?)
                }
                _ => {}
            }
        }
    } else {
        let axum::Form(fields) = axum::Form::<Vec<(String, String)>>::from_request(request, &())
            .await
            .map_err(|e| http_error(StatusCode::UNPROCESSABLE_ENTITY, e.body_text()))?;
        for (name, value) in fields {
            match name.as_str() {
                "text" => form.text = Some(value),
                "voice_url" => form.voice_url = Some(value),
                "voice_path" => form.voice_path = Some(value),
                "temperature" => form.temperature = Some(parse_number(&value)?),
                "eos_threshold" => form.eos_threshold = Some(parse_number(&value)?),
                "max_tokens" => form.max_tokens = Some(parse_number(&value)?),
                _ => {}
            }
        }
    }
    Ok(form)
}

fn parse_number<T: std::str::FromStr>(value: &str) -> Result<T, Response> {
    value
        .parse()
        .map_err(|_| http_error(StatusCode::BAD_REQUEST, "Invalid numeric option"))
}

fn authorized(headers: &HeaderMap) -> bool {
    match std::env::var("SONATA_POCKET_AUTH") {
        Ok(token) if !token.is_empty() => {
            headers
                .get(header::AUTHORIZATION)
                .and_then(|h| h.to_str().ok())
                == Some(format!("Bearer {token}").as_str())
        }
        _ => true,
    }
}

async fn prepare_voice<Q: CpuBackend>(State(app): State<Shared<Q>>, request: Request) -> Response
where
    TtsModel<Q>: Send + Sync,
    VoiceState<Q>: Send + Sync,
{
    if !authorized(request.headers()) {
        return http_error(StatusCode::UNAUTHORIZED, "Unauthorized");
    }
    let form = match read_form(request).await {
        Ok(form) => form,
        Err(error) => return error,
    };
    let Some(path) = form.voice_path else {
        return http_error(StatusCode::BAD_REQUEST, "voice_path required");
    };
    if !app.allow_local_voices || !local_speaker_path_allowed(&path) {
        return http_error(
            StatusCode::FORBIDDEN,
            "Local speaker paths are disabled or invalid",
        );
    }
    match tokio::task::spawn_blocking(move || cached_voice(&app, &path, false, false).map(|_| ()))
        .await
    {
        Ok(Ok(())) => axum::Json(serde_json::json!({"prepared":true})).into_response(),
        Ok(Err(error)) => internal_error(error),
        Err(error) => internal_error(error),
    }
}

async fn text_to_speech<Q: CpuBackend>(State(app): State<Shared<Q>>, request: Request) -> Response
where
    TtsModel<Q>: Send + Sync,
    VoiceState<Q>: Send + Sync,
{
    if !authorized(request.headers()) {
        return http_error(StatusCode::UNAUTHORIZED, "Unauthorized");
    }
    let trace = crate::startup_trace::Trace::new();
    let form = match read_form(request).await {
        Ok(form) => form,
        Err(response) => return response,
    };
    let Some(text) = form.text else {
        return (
            StatusCode::UNPROCESSABLE_ENTITY,
            axum::Json(serde_json::json!({ "detail": [{
                "type": "missing", "loc": ["body", "text"], "msg": "Field required", "input": null
            }]})),
        )
            .into_response();
    };
    if text.trim().is_empty() {
        return http_error(StatusCode::BAD_REQUEST, "Text cannot be empty");
    }
    if form
        .temperature
        .is_some_and(|v| !v.is_finite() || !(0.0..=2.0).contains(&v))
        || form
            .eos_threshold
            .is_some_and(|v| !v.is_finite() || !(-10.0..=0.0).contains(&v))
        || form.max_tokens.is_some_and(|v| v == 0 || v > 50)
    {
        return http_error(StatusCode::BAD_REQUEST, "Generation option out of range");
    }
    let temperature = form.temperature;
    let eos_threshold = form.eos_threshold;
    let max_tokens = form
        .max_tokens
        .unwrap_or(crate::defaults::MAX_TOKEN_PER_CHUNK);
    if [
        form.voice_url.is_some(),
        form.voice_path.is_some(),
        form.voice_wav.is_some(),
    ]
    .into_iter()
    .filter(|v| *v)
    .count()
        > 1
    {
        return http_error(
            StatusCode::BAD_REQUEST,
            "Provide only one of voice_url, voice_path and voice_wav",
        );
    }

    let voice_app = app.clone();
    crate::startup_trace::mark(&trace, "form_ready");
    let voice = tokio::task::spawn_blocking(move || -> Result<Arc<VoiceState<Q>>, Response> {
        let app = voice_app;
        if let Some(path) = form.voice_path {
            if !app.allow_local_voices {
                return Err(http_error(
                    StatusCode::FORBIDDEN,
                    "Local speaker paths are disabled",
                ));
            }
            if !local_speaker_path_allowed(&path) {
                return Err(http_error(
                    StatusCode::BAD_REQUEST,
                    "Local speaker must be a .safetensors bank, not a recording",
                ));
            }
            cached_voice(&app, &path, false, false).map_err(internal_error)
        } else if let Some(voice_url) = form.voice_url {
            let allowed = voice_url.starts_with("http://")
                || voice_url.starts_with("https://")
                || voice_url.starts_with("hf://")
                || crate::defaults::is_predefined_voice(&voice_url);
            if !allowed {
                return Err(http_error(
                    StatusCode::BAD_REQUEST,
                    "voice_url must start with http://, https://, or hf://",
                ));
            }
            let voice = cached_voice(&app, &voice_url, false, false).map_err(internal_error)?;
            log::warn!("Using voice from URL: {voice_url}");
            Ok(voice)
        } else if let Some((file_name, data)) = form.voice_wav {
            // Keep the extension, the audio decoder goes by it.
            let suffix = file_name
                .as_deref()
                .and_then(|name| std::path::Path::new(name).extension())
                .map(|ext| format!(".{}", ext.to_string_lossy()))
                .unwrap_or_else(|| ".wav".to_string());
            let file = tempfile::Builder::new()
                .suffix(&suffix)
                .tempfile()
                .map_err(internal_error)?;
            std::fs::write(file.path(), &data).map_err(internal_error)?;
            let path = file.path().to_string_lossy().into_owned();
            cached_voice(&app, &path, true, true).map_err(internal_error)
        } else {
            cached_voice(&app, &app.default_voice, false, false).map_err(internal_error)
        }
    })
    .await;
    let voice = match voice {
        Ok(Ok(voice)) => voice,
        Ok(Err(response)) => return response,
        Err(e) => return internal_error(e),
    };
    crate::startup_trace::mark(&trace, "voice_ready");
    let trace_id = trace.as_ref().map_or(0, |t| t.id);
    let trace_for_response = trace.clone();
    // One token per request: cancelling this response must not cancel its successor.
    let stop = Arc::new(AtomicBool::new(false));
    let response_stop = stop.clone();

    let (tx, rx) = tokio::sync::mpsc::channel::<Result<Bytes, std::io::Error>>(64);
    std::thread::spawn(move || {
        let _guard = app.generation.lock().unwrap_or_else(|e| e.into_inner());
        crate::startup_trace::mark(&trace, "worker_lock_ready");
        crate::startup_trace::set(trace.clone());
        let sink = crate::audio::Unseekable(ChannelWriter {
            tx: tx.clone(),
            stop: &stop,
        });
        let mut writer =
            crate::audio::StreamingWavWriter::new(sink, app.model.sample_rate() as u32, false);
        let result = (|| -> Result<()> {
            if stop.load(Ordering::Relaxed) {
                crate::startup_trace::mark(&trace, "cancelled_before_generation");
                return Ok(());
            }
            app.model
                .set_generation_options(temperature, eos_threshold)?;
            writer.write_header_initial()?;
            let mut on_chunk = |pcm: &[f32]| -> Result<()> {
                crate::startup_trace::mark(&trace, "pcm_callback");
                writer.write_pcm(pcm)?;
                crate::startup_trace::mark(&trace, "pcm_enqueued");
                Ok(())
            };
            app.model.generate_audio_stream(
                &voice,
                &text,
                max_tokens,
                None,
                &stop,
                &mut on_chunk,
            )?;
            writer.finalize()?;
            Ok(())
        })();
        crate::startup_trace::mark(&trace, "generation_finished");
        crate::startup_trace::set(None);
        if let Some(t) = &trace {
            t.finish(result.is_ok());
        }
        if let Err(e) = result
            && !stop.load(Ordering::Relaxed)
        {
            log::error!("Error in generation: {e:#}");
            let _ = tx.blocking_send(Err(std::io::Error::other(format!("{e:#}"))));
        }
    });

    let body = Body::from_stream(ObservedResponse {
        inner: tokio_stream::wrappers::ReceiverStream::new(rx),
        trace: trace_for_response,
        stop: response_stop,
    });
    Response::builder()
        .header("x-pocket-trace-id", trace_id.to_string())
        .header(header::CONTENT_TYPE, "audio/wav")
        .header(
            header::CONTENT_DISPOSITION,
            "attachment; filename=generated_speech.wav",
        )
        .body(body)
        .unwrap()
}

/// Sends the WAV bytes to the response. When the client has gone, raises `stop`, so that the
/// generation ends instead of finishing for nobody.
struct ChannelWriter<'a> {
    tx: tokio::sync::mpsc::Sender<Result<Bytes, std::io::Error>>,
    stop: &'a AtomicBool,
}

struct ObservedResponse {
    inner: tokio_stream::wrappers::ReceiverStream<Result<Bytes, std::io::Error>>,
    trace: Option<Arc<crate::startup_trace::Trace>>,
    stop: Arc<AtomicBool>,
}

impl tokio_stream::Stream for ObservedResponse {
    type Item = Result<Bytes, std::io::Error>;
    fn poll_next(
        mut self: std::pin::Pin<&mut Self>,
        cx: &mut std::task::Context<'_>,
    ) -> std::task::Poll<Option<Self::Item>> {
        tokio_stream::Stream::poll_next(std::pin::Pin::new(&mut self.inner), cx)
    }
}

impl Drop for ObservedResponse {
    fn drop(&mut self) {
        if let Some(trace) = &self.trace {
            trace.response_dropped();
        }
        self.stop.store(true, Ordering::Relaxed);
        crate::startup_trace::mark(&self.trace, "stop_flag_set");
    }
}

impl std::io::Write for ChannelWriter<'_> {
    fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
        if self.stop.load(Ordering::Relaxed) {
            return Err(std::io::Error::new(
                std::io::ErrorKind::BrokenPipe,
                "request cancelled",
            ));
        }
        if self
            .tx
            .blocking_send(Ok(Bytes::copy_from_slice(buf)))
            .is_err()
        {
            let trace = crate::startup_trace::current();
            crate::startup_trace::mark(&trace, "output_send_failed");
            self.stop.store(true, Ordering::Relaxed);
            crate::startup_trace::mark(&trace, "stop_flag_set");
            return Err(std::io::Error::new(
                std::io::ErrorKind::BrokenPipe,
                "client disconnected",
            ));
        }
        Ok(buf.len())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

fn cached_voice<Q: CpuBackend>(
    app: &App<Q>,
    source: &str,
    truncate: bool,
    upload: bool,
) -> Result<Arc<VoiceState<Q>>> {
    let mut resolved = app.model.resolve_voice(source, truncate, upload)?;
    // Single-flight preparation: simultaneous requests cannot prepare the same
    // speaker twice, insert duplicates, or race a partially written disk cache.
    let mut cache = app.voice_cache.lock().unwrap_or_else(|e| e.into_inner());
    if !upload {
        if let Some((key, voice)) = cache.get_unchanged(&resolved.identity, &resolved.stamp) {
            log::info!(
                "SPEAKER_CACHE {{\"event\":\"memory_hit\",\"key\":\"{}\",\"retained\":{}}}",
                key,
                cache.len()
            );
            return Ok(voice);
        }
    }
    app.model.fingerprint_voice_source(&mut resolved)?;
    if let Some(voice) = cache.get(&resolved.identity) {
        log::info!(
            "SPEAKER_CACHE {{\"event\":\"memory_hit\",\"key\":\"{}\",\"retained\":{}}}",
            resolved.identity.key,
            cache.len()
        );
        return Ok(voice);
    }
    let voice = Arc::new(app.model.prepare_cached_voice(&resolved)?);
    let key = resolved.identity.key.clone();
    cache.insert_versioned(resolved.identity, resolved.stamp, voice.clone());
    log::info!(
        "SPEAKER_CACHE {{\"event\":\"retained\",\"key\":\"{}\",\"retained\":{}}}",
        key,
        cache.len()
    );
    Ok(voice)
}

fn local_voice_host_allowed(host: &str) -> bool {
    host == "localhost"
        || host
            .parse::<std::net::IpAddr>()
            .is_ok_and(|ip| ip.is_loopback())
}

fn local_speaker_path_allowed(source: &str) -> bool {
    !source.contains("://")
        && std::path::Path::new(source)
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("safetensors"))
}

fn internal_error(e: impl std::fmt::Display) -> Response {
    log::error!("{e:#}");
    (StatusCode::INTERNAL_SERVER_ERROR, "Internal Server Error").into_response()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    #[test]
    fn local_speakers_require_loopback_and_are_never_wav_recordings() {
        for host in ["localhost", "127.0.0.1", "::1"] {
            assert!(local_voice_host_allowed(host));
        }
        for host in ["0.0.0.0", "::", "192.168.1.2", "example.com"] {
            assert!(!local_voice_host_allowed(host));
        }
        assert!(local_speaker_path_allowed("voice.safetensors"));
        assert!(!local_speaker_path_allowed("voice.wav"));
        assert!(!local_speaker_path_allowed("voice.npy"));
        assert!(!local_speaker_path_allowed(
            "https://example.com/voice.safetensors"
        ));
    }

    #[test]
    fn response_drop_cancels_only_its_own_request_without_tracing() {
        let (_tx, rx) = tokio::sync::mpsc::channel(1);
        let stop = Arc::new(AtomicBool::new(false));
        let next_stop = AtomicBool::new(false);
        let response = ObservedResponse {
            inner: tokio_stream::wrappers::ReceiverStream::new(rx),
            trace: None,
            stop: stop.clone(),
        };
        drop(response);
        assert!(stop.load(Ordering::Relaxed));
        assert!(!next_stop.load(Ordering::Relaxed));
    }

    #[test]
    fn response_drop_unblocks_a_full_pcm_channel() {
        let (tx, rx) = tokio::sync::mpsc::channel(1);
        tx.try_send(Ok(Bytes::from_static(b"queued"))).unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        let worker_stop = stop.clone();
        let response = ObservedResponse {
            inner: tokio_stream::wrappers::ReceiverStream::new(rx),
            trace: None,
            stop: stop.clone(),
        };
        let (done_tx, done_rx) = std::sync::mpsc::channel();
        let worker = std::thread::spawn(move || {
            let mut writer = ChannelWriter {
                tx,
                stop: &worker_stop,
            };
            done_tx.send(writer.write(b"new").is_err()).unwrap();
        });
        drop(response);
        assert!(
            done_rx
                .recv_timeout(std::time::Duration::from_secs(2))
                .unwrap()
        );
        worker.join().unwrap();
        assert!(stop.load(Ordering::Relaxed));
    }

    #[test]
    fn cancelled_writer_does_not_enqueue_audio() {
        let (tx, mut rx) = tokio::sync::mpsc::channel(1);
        let stop = AtomicBool::new(true);
        let mut writer = ChannelWriter { tx, stop: &stop };
        assert!(writer.write(b"obsolete").is_err());
        assert!(rx.try_recv().is_err());
    }
}
