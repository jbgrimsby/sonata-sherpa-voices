"""Remove reviewed diagnostic paths from two pinned, unsigned release DLLs.

Equal-length .rdata changes only; fail closed for unknown binaries/paths/sections.
This is not a generic binary scrubber and never downloads or publishes anything.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct


FILES = {
    'synthDrivers/sonata_sherpa/engine/sherpa-onnx-c-api.dll':
        ('8c5b9b02a734c3067ea46ec22accd1f0f488b8fe5c46a8f6d2eee94f4d29eb75', 'diagnostics', 259),
    'synthDrivers/sonata_sherpa/sonata-misaki.dll':
        ('301a2bf170803ca4015a580e7de007275c04b4899439a4ef68d48c205ca74a9a', 'symbols', 1),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sections(data):
    if data[:2] != b'MZ':
        raise ValueError('Not PE')
    pe = struct.unpack_from('<I', data, 60)[0]
    if data[pe:pe+4] != b'PE\0\0':
        raise ValueError('Missing PE signature')
    count, optional = struct.unpack_from('<H', data, pe+6)[0], pe+24
    size = struct.unpack_from('<H', data, pe+20)[0]
    if struct.unpack_from('<H', data, optional)[0] != 0x20b:
        raise ValueError('Only the reviewed PE32+ layout is supported')
    if struct.unpack_from('<I', data, optional+64)[0]:
        raise ValueError('Do not invalidate a PE checksum')
    if data[optional+144:optional+152] != b'\0'*8:
        raise ValueError('Never modify a signed binary')
    result = []
    for index in range(count):
        entry = optional+size+40*index
        raw_size, offset = struct.unpack_from('<II', data, entry+16)
        result.append((data[entry:entry+8].rstrip(b'\0'), offset, raw_size,
                       struct.unpack_from('<I', data, entry+36)[0],
                       struct.unpack_from('<I', data, entry+12)[0]))
    return optional, result


def sanitize_bytes(data, kind, build_root, expected_count):
    optional, layout = sections(data)
    prefix = str(build_root).rstrip('\\/').encode('ascii') + b'\\'
    hits = list(re.finditer(re.escape(prefix), data))
    if len(hits) != expected_count:
        raise ValueError('Unexpected number of reviewed paths')
    changes = []
    for hit in hits:
        start, end = hit.start(), data.index(b'\0', hit.start())
        section = next((s for s in layout if s[1] <= start and end < s[1]+s[2]), None)
        if section is None or section[0] != b'.rdata' or section[3] & 0x20000000:
            raise ValueError('Path outside nonexecutable .rdata')
        literal = data[start:end]
        if kind == 'diagnostics':
            tail = literal[len(prefix):]
            normalized = tail.replace(b'\\', b'/')
            if not normalized.startswith((b'sherpa-master-extract/sherpa-onnx-master/sherpa-onnx/',
                                          b'sherpa-inflect-build/_deps/')):
                raise ValueError('Unreviewed Sherpa path')
            if not re.search(rb'\.(?:cc|h)(?::|$)', tail):
                raise ValueError('Not a reviewed diagnostic source location')
            replacement = b'/source' + b'_'*(len(prefix)-8) + b'/'
            changes.append((start, start+len(prefix), replacement))
        elif kind == 'symbols':
            if not literal.endswith(b'\\native\\sonata-misaki.pdb') or data[start-24:start-20] != b'RSDS':
                raise ValueError('Not the reviewed CodeView PDB location')
            # Require this exact string to belong to a type-2 debug directory.
            debug_rva, debug_size = struct.unpack_from('<II', data, optional+112+6*8)
            debug_section = next(s for s in layout if s[4] <= debug_rva < s[4]+s[2])
            debug_offset = debug_section[1]+debug_rva-debug_section[4]
            match = False
            for entry in range(debug_offset, debug_offset+debug_size, 28):
                typ, length, _, raw = struct.unpack_from('<IIII', data, entry+12)
                match |= typ == 2 and raw == start-24 and raw+length == end+1
            if not match:
                raise ValueError('PDB string is not the whole CodeView debug payload')
            name = b'sonata-misaki.pdb'
            replacement = b'_'*(len(literal)-len(name)) + name
            changes.append((start, end, replacement))
        else:
            raise ValueError('Unknown operation')
    result = bytearray(data)
    for start, end, replacement in changes:
        if len(replacement) != end-start:
            raise ValueError('Layout-changing replacement forbidden')
        result[start:end] = replacement
    result = bytes(result)
    # Every byte outside the explicit path ranges is preserved, including all
    # headers, code, imports, exports, relocations, resources and debug IDs.
    cursor = 0
    for start, end, _ in changes:
        if result[cursor:start] != data[cursor:start]:
            raise ValueError('Non-path bytes changed')
        cursor = end
    if result[cursor:] != data[cursor:] or len(result) != len(data):
        raise ValueError('Non-path bytes or file length changed')
    executable = {}
    for name, offset, length, flags, _ in layout:
        if flags & 0x20000000:
            if data[offset:offset+length] != result[offset:offset+length]:
                raise ValueError('Executable instructions changed')
            executable[name.decode()] = sha(result[offset:offset+length])
    return result, dict(beforeSHA256=sha(data), afterSHA256=sha(result),
                        changedStrings=len(changes), changedBytes=sum(a != b for a,b in zip(data,result)),
                        executableSections=executable, outsidePathRangesUnchanged=True,
                        fileLengthUnchanged=True, operation=kind)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--build-root', type=Path, required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if args.receipt.exists():
        raise FileExistsError('Preserve the existing receipt')
    plans, report = {}, dict(applied=args.apply, files={})
    for name, (digest, kind, count) in FILES.items():
        data = (args.root/name).read_bytes()
        if sha(data) != digest:
            raise ValueError('Unreviewed original DLL identity: '+name)
        result, detail = sanitize_bytes(data, kind, args.build_root, count)
        if str(Path.home()).encode().lower() in result.lower():
            raise ValueError('Residual home path: '+name)
        plans[name], report['files'][name] = result, detail
    if args.apply:
        for name, result in plans.items():
            (args.root/name).write_bytes(result)
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
