//! Opt-in local diagnostic timestamps. No text, audio, paths or credentials are logged.
use std::{
    cell::RefCell,
    collections::BTreeMap,
    sync::{
        Arc, Mutex,
        atomic::{AtomicU64, Ordering},
    },
    time::Instant,
};

static NEXT: AtomicU64 = AtomicU64::new(1);
thread_local! { static CURRENT: RefCell<Option<Arc<Trace>>> = const { RefCell::new(None) }; }
pub struct Trace {
    pub id: u64,
    start: Instant,
    marks: Mutex<BTreeMap<&'static str, f64>>,
}
impl Trace {
    pub fn new() -> Option<Arc<Self>> {
        if std::env::var("POCKET_STARTUP_TRACE").as_deref() != Ok("1") {
            return None;
        }
        Some(Arc::new(Self {
            id: NEXT.fetch_add(1, Ordering::Relaxed),
            start: Instant::now(),
            marks: Mutex::new(BTreeMap::new()),
        }))
    }
    pub fn mark(&self, name: &'static str) {
        self.value(name, self.start.elapsed().as_secs_f64() * 1000.0);
    }
    pub fn value(&self, name: &'static str, value: f64) {
        self.marks.lock().unwrap().entry(name).or_insert(value);
    }
    pub fn update(&self, name: &'static str, value: f64) {
        self.marks.lock().unwrap().insert(name, value);
    }
    pub fn stamp(&self, name: &'static str) {
        self.update(name, self.start.elapsed().as_secs_f64() * 1000.0);
    }
    /// Snapshot only: the response owner is responsible for setting its stop flag.
    pub fn response_dropped(&self) {
        let mut marks = self.marks.lock().unwrap();
        marks
            .entry("response_dropped")
            .or_insert(self.start.elapsed().as_secs_f64() * 1000.0);
        for (source, destination) in [
            ("current_chunk", "chunk_at_response_drop"),
            ("active_decode_start", "decode_start_at_response_drop"),
            ("active_decode_end", "decode_end_at_response_drop"),
            ("active_decode_frames", "decode_frames_at_response_drop"),
            ("latents_produced_total", "latents_at_response_drop"),
            ("active_generate_start", "generate_start_at_response_drop"),
            ("active_generate_end", "generate_end_at_response_drop"),
        ] {
            if let Some(value) = marks.get(source).copied() {
                marks.entry(destination).or_insert(value);
            }
        }
    }
    pub fn finish(&self, ok: bool) {
        eprintln!(
            "STARTUP_TRACE {}",
            serde_json::json!({"id": self.id, "ok": ok, "millisecondsFromRequest": *self.marks.lock().unwrap()})
        );
    }
}
pub fn current() -> Option<Arc<Trace>> {
    CURRENT.with(|c| c.borrow().clone())
}
pub fn set(trace: Option<Arc<Trace>>) {
    CURRENT.with(|c| *c.borrow_mut() = trace);
}
pub fn mark(trace: &Option<Arc<Trace>>, name: &'static str) {
    if let Some(t) = trace {
        t.mark(name);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_mark_is_retained_and_context_is_thread_local() {
        let trace = Arc::new(Trace {
            id: 0,
            start: Instant::now(),
            marks: Mutex::new(BTreeMap::new()),
        });
        trace.value("first", 2.0);
        trace.value("first", 7.0);
        assert_eq!(trace.marks.lock().unwrap()["first"], 2.0);
        set(Some(trace));
        assert_eq!(current().unwrap().id, 0);
        assert!(std::thread::spawn(|| current().is_none()).join().unwrap());
        set(None);
        assert!(current().is_none());
    }

    #[test]
    fn response_drop_snapshot_keeps_the_first_observed_work() {
        let trace = Trace {
            id: 0,
            start: Instant::now(),
            marks: Mutex::new(BTreeMap::new()),
        };
        trace.update("active_decode_start", 10.0);
        trace.update("active_decode_frames", 9.0);
        trace.update("latents_produced_total", 26.0);
        trace.response_dropped();
        let first_drop = trace.marks.lock().unwrap()["response_dropped"];
        trace.update("active_decode_frames", 1.0);
        trace.update("latents_produced_total", 45.0);
        trace.response_dropped();
        let marks = trace.marks.lock().unwrap();
        assert_eq!(marks["decode_frames_at_response_drop"], 9.0);
        assert_eq!(marks["latents_at_response_drop"], 26.0);
        assert_eq!(marks["response_dropped"], first_drop);
        assert!(!marks.contains_key("stop_flag_set"));
    }
}
