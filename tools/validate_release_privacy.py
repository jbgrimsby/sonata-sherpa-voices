"""Scan every package member, including binaries, without printing sensitive text."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile


def inspect(package):
    home = Path.home()
    forms = (str(home), home.as_posix(), str(home).replace('\\', '\\\\'),
             'E:/Codex', 'E:\\Codex')
    needles = [s.encode(encoding).lower() for s in forms
               for encoding in ('utf8', 'utf-16-le', 'utf-16-be')]
    credentials = re.compile(rb'(?:ghp_|github_pat_|sk-proj-)[A-Za-z0-9_\-]{20,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')
    findings, count = [], 0
    with zipfile.ZipFile(package) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            count += 1
            data = archive.read(member)
            lower = data.lower()
            if any(needle in lower for needle in needles) or credentials.search(data):
                findings.append(member.filename)
        if archive.testzip() is not None:
            raise ValueError('Archive integrity failure')
    with package.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return dict(status='failed' if findings else 'passed', filesScanned=count,
                sha256=digest, flaggedFiles=findings,
                scope='All members, including native binaries; current home in three path forms and three encodings, local E: Codex staging roots, credential/private-key patterns. Pattern scan, not an absolute proof that no secret exists.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    result = inspect(args.package)
    if args.report:
        if args.report.exists():
            raise FileExistsError('Preserve prior report')
        args.report.write_text(json.dumps(result, indent=2)+'\n', encoding='utf8')
    print(json.dumps(result))
    raise SystemExit(1 if result['flaggedFiles'] else 0)


if __name__ == '__main__':
    main()
