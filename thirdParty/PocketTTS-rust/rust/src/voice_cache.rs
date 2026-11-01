//! Content-bound persistent speaker states and a four-entry, true LRU.
use anyhow::Result;
use sha2::{Digest, Sha256};
use std::collections::{HashMap, VecDeque};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::Arc;

// Bump when conditioning, native state layout, or conversion semantics change.
pub const FORMAT: &str = "sonata-pocket-rust-speaker-v1";
pub const CAPACITY: usize = 4;

pub fn hash_bytes(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

pub fn hash_file(path: &Path) -> Result<String> {
    let mut stream = std::fs::File::open(path)?;
    let mut digest = Sha256::new();
    let mut buffer = [0u8; 65536];
    loop {
        let n = stream.read(&mut buffer)?;
        if n == 0 {
            break;
        }
        digest.update(&buffer[..n]);
    }
    Ok(format!("{:x}", digest.finalize()))
}

/// NTFS/ReFS change time and file ID detect in-place edits and replacements even
/// when size and user-settable last-write time are restored. Unsupported file
/// systems deliberately fall back to hashing, never just size/mtime guessing.
pub fn change_stamp(path: &Path) -> Result<Option<String>> {
    let file = std::fs::File::open(path)?;
    #[cfg(windows)]
    {
        use std::ffi::c_void;
        use std::os::windows::io::AsRawHandle;
        #[repr(C)]
        #[derive(Default)]
        struct Basic {
            creation: i64,
            access: i64,
            write: i64,
            change: i64,
            attributes: u32,
        }
        #[repr(C)]
        #[derive(Default)]
        struct Id {
            volume: u64,
            identifier: [u8; 16],
        }
        #[link(name = "kernel32")]
        unsafe extern "system" {
            fn GetFileInformationByHandleEx(
                handle: *mut c_void,
                class: i32,
                info: *mut c_void,
                size: u32,
            ) -> i32;
            fn GetVolumeInformationByHandleW(
                handle: *mut c_void,
                name: *mut u16,
                name_size: u32,
                serial: *mut u32,
                max_component: *mut u32,
                flags: *mut u32,
                fs: *mut u16,
                fs_size: u32,
            ) -> i32;
        }
        let mut basic = Basic::default();
        let mut id = Id::default();
        let mut fs = [0u16; 64];
        let handle = file.as_raw_handle();
        let supported = unsafe {
            GetFileInformationByHandleEx(
                handle,
                0,
                (&mut basic as *mut Basic).cast(),
                std::mem::size_of::<Basic>() as u32,
            ) != 0
                && GetFileInformationByHandleEx(
                    handle,
                    18,
                    (&mut id as *mut Id).cast(),
                    std::mem::size_of::<Id>() as u32,
                ) != 0
                && GetVolumeInformationByHandleW(
                    handle,
                    std::ptr::null_mut(),
                    0,
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                    fs.as_mut_ptr(),
                    fs.len() as u32,
                ) != 0
        };
        let fs =
            String::from_utf16_lossy(&fs[..fs.iter().position(|v| *v == 0).unwrap_or(fs.len())]);
        if supported && basic.change != 0 && (fs == "NTFS" || fs == "ReFS") {
            return Ok(Some(hash_bytes(
                format!(
                    "{}|{}|{}|{}|{:?}",
                    file.metadata()?.len(),
                    basic.write,
                    basic.change,
                    id.volume,
                    id.identifier
                )
                .as_bytes(),
            )));
        }
    }
    #[cfg(not(windows))]
    let _ = file;
    Ok(None)
}

#[derive(Clone, Debug)]
pub struct Identity {
    pub key: String,
    pub owner: String,
    pub model: String,
    pub source: String,
    pub kind: String,
    pub truncate: bool,
}

impl Identity {
    pub fn new(model: &str, source: &str, kind: &str, truncate: bool, owner: &str) -> Self {
        let key = hash_bytes(format!("{FORMAT}|{model}|{source}|{kind}|{truncate}").as_bytes());
        Self {
            key,
            owner: owner.into(),
            model: model.into(),
            source: source.into(),
            kind: kind.into(),
            truncate,
        }
    }

    pub fn metadata(&self) -> HashMap<String, String> {
        [
            ("speaker_cache_format", FORMAT.to_string()),
            ("speaker_cache_key", self.key.clone()),
            ("speaker_cache_model", self.model.clone()),
            ("speaker_cache_source", self.source.clone()),
            ("speaker_cache_kind", self.kind.clone()),
            ("speaker_cache_truncate", self.truncate.to_string()),
        ]
        .into_iter()
        .map(|(k, v)| (k.into(), v))
        .collect()
    }

    pub fn matches(&self, metadata: &HashMap<String, String>) -> bool {
        self.metadata()
            .iter()
            .all(|(k, v)| metadata.get(k) == Some(v))
    }

    pub fn disk_path(&self, directory: &Path) -> PathBuf {
        // One owned companion per source/model/preprocessing route; replacing
        // a source replaces its own cache, rather than accumulating stale copies.
        let slot = hash_bytes(
            format!(
                "{}|{}|{}|{}",
                self.owner, self.model, self.kind, self.truncate
            )
            .as_bytes(),
        );
        directory.join(format!("{slot}.safetensors"))
    }
}

struct Entry<T> {
    identity: Identity,
    stamp: Option<String>,
    value: Arc<T>,
}

pub struct Speakers<T> {
    entries: VecDeque<Entry<T>>,
}

impl<T> Default for Speakers<T> {
    fn default() -> Self {
        Self {
            entries: VecDeque::new(),
        }
    }
}

impl<T> Speakers<T> {
    pub fn get_unchanged(
        &mut self,
        probe: &Identity,
        stamp: &Option<String>,
    ) -> Option<(String, Arc<T>)> {
        let stamp = stamp.as_ref()?;
        let index = self.entries.iter().position(|e| {
            e.identity.owner == probe.owner
                && e.identity.model == probe.model
                && e.identity.kind == probe.kind
                && e.identity.truncate == probe.truncate
                && e.stamp.as_ref() == Some(stamp)
        })?;
        let entry = self.entries.remove(index).unwrap();
        let result = (entry.identity.key.clone(), entry.value.clone());
        self.entries.push_back(entry);
        Some(result)
    }
    pub fn get(&mut self, identity: &Identity) -> Option<Arc<T>> {
        // Remove any stale state for the same source before a possible hit.
        self.entries
            .retain(|e| e.identity.owner != identity.owner || e.identity.key == identity.key);
        let index = self
            .entries
            .iter()
            .position(|e| e.identity.key == identity.key)?;
        let entry = self.entries.remove(index).unwrap();
        let value = entry.value.clone();
        self.entries.push_back(entry);
        Some(value)
    }

    #[cfg(test)]
    pub fn insert(&mut self, identity: Identity, value: Arc<T>) {
        self.insert_versioned(identity, None, value);
    }

    pub fn insert_versioned(&mut self, identity: Identity, stamp: Option<String>, value: Arc<T>) {
        self.entries
            .retain(|e| e.identity.key != identity.key && e.identity.owner != identity.owner);
        if self.entries.len() >= CAPACITY {
            self.entries.pop_front();
        }
        self.entries.push_back(Entry {
            identity,
            stamp,
            value,
        });
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn id(name: &str) -> Identity {
        Identity::new("model", name, "state", false, name)
    }

    #[test]
    fn fast_reuse_requires_a_trusted_unchanged_stamp_and_context() {
        let mut cache = Speakers::default();
        cache.insert_versioned(id("a"), Some("version-1".into()), Arc::new(123));
        assert!(cache.get_unchanged(&id("a"), &None).is_none());
        assert!(
            cache
                .get_unchanged(&id("a"), &Some("version-2".into()))
                .is_none()
        );
        let wrong_model = Identity::new("other", "a", "state", false, "a");
        assert!(
            cache
                .get_unchanged(&wrong_model, &Some("version-1".into()))
                .is_none()
        );
        assert_eq!(
            *cache
                .get_unchanged(&id("a"), &Some("version-1".into()))
                .unwrap()
                .1,
            123
        );
    }

    #[test]
    fn supported_change_stamp_detects_same_size_same_mtime_edits() {
        // Close the fixture's original writable handle. Windows may defer file
        // timestamps until every writable handle closes, unlike normal saved banks.
        let file = tempfile::NamedTempFile::new().unwrap().into_temp_path();
        std::fs::write(&file, b"aaaa").unwrap();
        let original_time = file.metadata().unwrap().modified().unwrap();
        let before = change_stamp(&file).unwrap();
        assert_eq!(before, change_stamp(&file).unwrap());
        std::fs::write(&file, b"bbbb").unwrap();
        std::fs::OpenOptions::new()
            .write(true)
            .open(&file)
            .unwrap()
            .set_times(std::fs::FileTimes::new().set_modified(original_time))
            .unwrap();
        if before.is_some() {
            assert_ne!(before, change_stamp(&file).unwrap());
        }
    }

    #[test]
    fn exactly_four_and_hits_promote_to_most_recent() {
        let mut cache = Speakers::default();
        for name in ["a", "b", "c", "d"] {
            cache.insert(id(name), Arc::new(name));
        }
        assert_eq!(cache.len(), 4);
        assert_eq!(*cache.get(&id("a")).unwrap(), "a");
        cache.insert(id("e"), Arc::new("e"));
        assert!(cache.get(&id("b")).is_none());
        assert!(cache.get(&id("a")).is_some());
        assert_eq!(cache.len(), 4);
    }

    #[test]
    fn replacing_same_source_removes_old_memory_state() {
        let mut cache = Speakers::default();
        cache.insert(id("a"), Arc::new(1));
        let new = Identity::new("model", "changed", "state", false, "a");
        assert!(cache.get(&new).is_none());
        assert_eq!(cache.len(), 0);
        cache.insert(new.clone(), Arc::new(2));
        assert_eq!(*cache.get(&new).unwrap(), 2);
    }

    #[test]
    fn fingerprints_bind_content_model_kind_and_preparation() {
        let original = id("a");
        for changed in [
            Identity::new("other", "a", "state", false, "a"),
            Identity::new("model", "b", "state", false, "a"),
            Identity::new("model", "a", "audio", false, "a"),
            Identity::new("model", "a", "state", true, "a"),
        ] {
            assert_ne!(original.key, changed.key);
            assert!(!original.matches(&changed.metadata()));
        }
        assert!(original.matches(&original.metadata()));
        assert!(!original.matches(&HashMap::new()));
        let mut bad = original.metadata();
        bad.insert("speaker_cache_format".into(), "old".into());
        assert!(!original.matches(&bad));
    }

    #[test]
    fn source_replacement_reuses_owned_disk_slot_but_not_identity() {
        let a = id("a");
        let b = Identity::new("model", "changed", "state", false, "a");
        assert_ne!(a.key, b.key);
        assert_eq!(
            a.disk_path(Path::new("cache")),
            b.disk_path(Path::new("cache"))
        );
    }

    #[test]
    fn live_request_can_hold_evicted_state_without_exceeding_retained_limit() {
        let mut cache = Speakers::default();
        cache.insert(id("a"), Arc::new(123));
        let active = cache.get(&id("a")).unwrap();
        for name in ["b", "c", "d", "e"] {
            cache.insert(id(name), Arc::new(0));
        }
        assert!(cache.get(&id("a")).is_none());
        assert_eq!(*active, 123);
        assert_eq!(cache.len(), 4);
    }

    #[test]
    fn file_content_not_timestamp_is_the_identity() {
        let file = tempfile::NamedTempFile::new().unwrap();
        std::fs::write(file.path(), b"aaaa").unwrap();
        let before = hash_file(file.path()).unwrap();
        std::fs::write(file.path(), b"bbbb").unwrap();
        assert_ne!(before, hash_file(file.path()).unwrap());
        std::fs::remove_file(file.path()).unwrap();
        assert!(hash_file(file.path()).is_err());
    }
}
