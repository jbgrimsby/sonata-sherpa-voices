"""Remove one unused SentencePiece build-install path from an unsigned PE.

Rust/MSVC source diagnostics must already be remapped by the compiler. CMake also
embeds INSTALL_DATADIR, an unused training-data lookup location in this inference
worker. Replace only its home prefix, byte-for-byte equal length, in .rdata.
Reject every other occurrence and preserve executable sections exactly.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import re

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("executable", type=Path)
parser.add_argument("--receipt", type=Path, required=True)
parser.add_argument("--build-prefix", type=Path,
    help="Explicit external pocket-target root for its one unused CMake data directory")
args = parser.parse_args()
data = args.executable.read_bytes()
assert data[:2] == b"MZ"
pe = struct.unpack_from("<I", data, 0x3c)[0]
assert data[pe:pe+4] == b"PE\0\0"
count = struct.unpack_from("<H", data, pe+6)[0]
optional_size = struct.unpack_from("<H", data, pe+20)[0]
optional = pe+24
assert struct.unpack_from("<H", data, optional)[0] == 0x20b
assert struct.unpack_from("<I", data, optional+64)[0] == 0, "Do not invalidate a PE checksum"
assert data[optional+112+32:optional+112+40] == b"\0"*8, "Never modify a signed executable"
sections = []
for index in range(count):
    start = optional+optional_size+40*index
    name = data[start:start+8].rstrip(b"\0")
    size, offset = struct.unpack_from("<II", data, start+16)
    flags = struct.unpack_from("<I", data, start+36)[0]
    sections.append((name, offset, size, flags))
prefix = (args.build_prefix.as_posix() if args.build_prefix else Path.home().as_posix()).encode("ascii")
assert len(prefix) >= len(b"/build/source")
assert data.count(prefix) == 1, "Expected only the one known CMake data-directory literal"
offset = data.index(prefix)
end = data.index(b"\0", offset)
literal = data[offset:end]
if args.build_prefix:
    assert args.build_prefix.is_absolute() and args.build_prefix.name == 'pocket-target'
    assert re.fullmatch(re.escape(prefix)+rb'/x86_64-pc-windows-msvc/release/build/sentencepiece-sys-[0-9a-f]+/out/sentencepiece',literal)
else:
    assert literal.startswith(prefix+b"/.cache/pocket-startup-build/")
    assert literal.endswith(b"/out/sentencepiece")
section = next(s for s in sections if s[1] <= offset and end < s[1]+s[2])
assert section[0] == b".rdata" and not section[3] & 0x20000000
replacement = b"/build/source"+b"_"*(len(prefix)-len(b"/build/source"))
result = data[:offset]+replacement+data[offset+len(prefix):]
assert len(result) == len(data)
for name, location, size, flags in sections:
    if flags & 0x20000000:
        assert result[location:location+size] == data[location:location+size]
for spelling in (str(Path.home()), Path.home().as_posix(),str(args.build_prefix or Path.home()),(args.build_prefix or Path.home()).as_posix()):
    assert spelling.encode() not in result and spelling.encode("utf-16-le") not in result
receipt = {"operation": "equal-length unused CMake INSTALL_DATADIR build-prefix removal",
           "occurrences": 1, "section": ".rdata", "executableSectionsUnchanged": True,
           "beforeSHA256": hashlib.sha256(data).hexdigest(),
           "afterSHA256": hashlib.sha256(result).hexdigest()}
assert not re.search(rb'[A-Za-z]:[\\/]Users[\\/]|[A-Za-z]:[\\/]Codex',result)
temporary = args.executable.with_suffix(".sanitized.tmp")
assert not temporary.exists()
try:
    temporary.write_bytes(result)
    os.replace(temporary, args.executable)
finally:
    temporary.unlink(missing_ok=True)
args.receipt.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
print(json.dumps(receipt, indent=2))
