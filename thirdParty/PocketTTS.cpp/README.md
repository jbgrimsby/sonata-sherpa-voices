# PocketTTS.cpp integration

This directory contains the source used to build Sonata's experimental native
Pocket TTS backend.

- Upstream: https://github.com/VolgaGerm/PocketTTS.cpp
- Upstream revision: `e801e7d6c2692121a39e80ae525cb5265174a495`
- License: MIT; see `LICENSE` in this directory.

Sonata's local changes add Windows shared-library exports, direct use of
Sonata NumPy voice embeddings, April 2026 Pocket-model generation settings,
cooperative stream cancellation, and full-embedding speaker cache identity.

`ptt_set_eos_startup_frames(handle, frames)` explicitly delays *EOS acceptance*,
not audio delivery (0..6,default0). Sonata opts in6only for its exact qualified
English WER-RL export,matching Kyutai a228e82's startup rule. Other callers keep
existing stopping behavior. `ptt_get_last_stream_trace(handle)` returns a borrowed
JSON buffer containing numeric termination/decoder evidence,no text or speaker
content. Read it only after `ptt_stream_end` has joined the request;its lifetime
ends when another stream begins. The buffer is not a thread-safe polling API.

An isolated Africa TTS assessment adds two explicit, opt-in C API options:
`ptt_set_verbatim_text(handle, 1)` preserves prepared IPA without the ordinary
capitalization/punctuation/padding rules, and
`ptt_set_snapshot_compaction(handle, 0)` preserves full right-aligned rotating
attention caches instead of applying the existing prefix-cache optimization.
Set these before preparing/generating voices; cache-layout changes are rejected
once conditioned voices exist. Existing callers retain their original defaults.
This does not add a catalog entry, change the driver adapter or deploy a DLL.
The published graph weights can be aliased to the expected filenames; their
encoder already supplies BOS, so callers must not prepend it again. The HF
Unigram tokenizer can be serialized as SentencePiece without changing IDs;
the assessment requires native token parity, not a presumed format equivalence.
See the existing maintenance record `africaTtsCppAssessment20261107` for exact
trial provenance, speed, ASR and unresolved production-acceptance qualifications.

Native byte classification/casing is explicitly ASCII-only, preserving UTF-8
leading and continuation bytes independently of the caller's C locale. This
avoids CP1252 corrupting non-English text or finding whitespace inside a Unicode
character without changing process or Windows locale settings. Model-specific
Unicode/text policy remains with the caller and matching tokenizer. The optional
`PTT_BUILD_TEXT_TESTS` target exercises the actual implementation on Windows.
The backend also recognizes the portable delta-KV, merged-flow, and
delta-decoder graph layouts introduced by PocketTTS-RAVEN revision
`983c9095b5ef6dbcb7cd5c57301ffee78633c4df`, and includes that revision's
optional custom attention kernel. The Windows DLL must be compiled with
`clang-cl`; an ordinary MSVC build retains the portable graph support but
cannot register the custom operator. Model selection falls back automatically
to Sonata's existing graph layouts when Raven files are not present.

Sonata additionally supports an experimental mixed-precision Raven graph named
`flow_lm_main_delta_attn_flow_fp16kv_int8.onnx`. Its six historical attention
caches are stored as FP16 while fresh projections, masking, softmax, and output
accumulation remain FP32. `tools/make_attention_tail_fp16kv_onnx.py` creates the
variant from Raven's FP32 custom-attention graph. The universal clang-cl build
uses a runtime-gated AVX2/F16C/FMA kernel; CPUs without all three features do
not select this graph automatically. On the two-thread i5-8400 test system the
variant improved median throughput from about 3.92x to 4.10x real time, reduced
working-set memory by about 30 MiB, and preserved deterministic
Bob-to-Chuck-to-Bob switching. No catalog model is changed merely by including
this optional support.

The validated Windows kernel build used LLVM/Clang 23.1.2 with the Visual
Studio 2022 x64 developer environment and CMake's Ninja generator. Keep the
standard release optimization flags; `/fp:fast` is intentionally excluded
because Raven's softmax implementation relies on IEEE infinity.
The shared-library interface also honors each bundle's
`append_terminal_punctuation` setting so language models trained without
punctuation are not silently given a terminal period.
The complete identity is required because current voice banks share an
identical opening frame; using that frame alone pinned the first selected
speaker. The native backend retains a bounded four-entry LRU of fully
conditioned speaker states so event-oriented clients can alternate speakers
without repeating the expensive conditioning pass. Caller-supplied embeddings
are isolated from the disk-cache identity of an earlier WAV-backed voice so a
cache eviction cannot pin later speakers to that previous voice. The compiled library is stored at
`synthDrivers/sonata_sherpa/pocket_cpp/pocket_tts.dll`.

Sonata's embedding API also accepts an explicit content-addressed KV-cache
path. This permits NumPy voice banks to restore fully conditioned state across
helper processes without exposing WAV recordings as speakers. Cache files are
written through a temporary file and atomically replaced.

