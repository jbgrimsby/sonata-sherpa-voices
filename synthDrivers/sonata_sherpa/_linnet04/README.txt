LinnetTTS 0.4.0 Windows x64 CPU runtime

Copyright 2026 Wiseport Ltd. (VoxRT). Apache-2.0; see LICENSE and NOTICE.
Unmodified source: https://github.com/VoxRT/LinnetTTS/tree/cdb88d37777306f688537723935fc93ec816625c
Not an upstream-published Windows binary. Built locally offline from that exact
source using its locked dependencies and the existing Windows MSVC Rust toolchain.
Build and full source/crate checksums: validation-records/linnet-04-qualification-20261224.json.gz
Command: cargo build --release --target x86_64-pc-windows-msvc -p linnet-tts --offline
Original DLL SHA256 995131235f2efc4d98b60b3d601ad8138355bf0325afee493bc363769f6e1169
Source payload DLL SHA256 52aa5280223e342654597fb470ea174968bcfcd1b7d575a2606f2040f3acdf75
Privacy transformation: five local build-prefix strings in non-executable
diagnostics are replaced with equal-length neutral prefixes. All executable
sections and every other byte are unchanged. Source and learned assets are
unchanged. Exact transformation: tools/sanitize_linnet04_paths1224.py;
validation-records/linnet-04-production-20261224.json.gz retains its receipt.
All compile-time crate notices are retained in THIRD-PARTY-NOTICES.txt.
Model weights, tokenizers, speaker files and model cards download separately
through Voice Manager with per-file SHA256 and size checks. No encoder/cloning.
