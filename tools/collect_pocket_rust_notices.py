"""Collect locked Rust dependency notices without emitting local machine paths."""
import json
from pathlib import Path
import subprocess
import argparse
import os
import re
import tomllib

root = Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--source',type=Path,default=root/'thirdParty/PocketTTS-rust/rust')
parser.add_argument('--output',type=Path,default=root/'synthDrivers/sonata_sherpa/pocket_rust/DEPENDENCY-LICENSES.txt')
parser.add_argument('--title',default='Pocket small runtime')
parser.add_argument('--package',help='Only normal/build dependencies of this native package')
args=parser.parse_args()
vendor = args.source
if args.package:
    tree=subprocess.check_output(['cargo','tree','-p',args.package,'--locked','--offline',
                                  '--target','x86_64-pc-windows-msvc','--edges','normal,build',
                                  '--prefix','none','--format','{p}'],cwd=vendor,text=True)
    identities=set(re.findall(r'^([\w-]+) v([^\s]+)',tree,re.M))
    workspace=tomllib.loads((vendor/'Cargo.toml').read_text('utf8'))['workspace']['package']
    registry=Path(os.environ.get('CARGO_HOME',Path.home()/'.cargo'))/'registry/src'
    packages=[]
    for name,version in identities:
        folders=[vendor/name] if (vendor/name/'Cargo.toml').is_file() else list(registry.glob('*/'+name+'-'+version))
        if len(folders)!=1:raise ValueError('Cannot uniquely locate locked dependency '+name+' '+version)
        folder=folders[0];data=tomllib.loads((folder/'Cargo.toml').read_text('utf8'))['package']
        def field(key):
            value=data.get(key)
            return workspace.get(key) if isinstance(value,dict) and value.get('workspace') else value
        packages.append(dict(name=name,version=version,license=field('license'),
                             license_file=field('license-file'),repository=field('repository'),
                             source=None if folder.parent==vendor else 'registry+',manifest_path=str(folder/'Cargo.toml')))
    metadata={'packages':packages}
else:
    metadata = json.loads(subprocess.check_output(["cargo", "metadata", "--format-version", "1", "--locked", "--offline", "--filter-platform", "x86_64-pc-windows-msvc"], cwd=vendor))
text = [args.title+": resolved dependency license notices\n",
        "Includes licenses of packages resolved by the locked build, including some build/platform packages not linked into this Windows executable. No model weights are included.\n",
        "MPL-2.0 covered dependencies are unmodified. Exact corresponding source archives are identified below. They remain under MPL-2.0, not the add-on's blanket license.\n"]
for package in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
    folder = Path(package["manifest_path"]).parent
    text.append("\n"+"="*72+f"\n{package['name']} {package['version']}\nLicense: {package.get('license')}\n")
    if package.get("source", "") and package["source"].startswith("registry+"):
        text.append(f"Corresponding source: https://crates.io/api/v1/crates/{package['name']}/{package['version']}/download\n")
    elif package.get("repository"):
        text.append("Corresponding source: "+package["repository"]+"\n")
    candidates = set()
    if package.get("license_file"):
        candidates.add(folder/package["license_file"])
    for pattern in ["LICENSE*", "COPYING*", "NOTICE*", "**/third_party/**/LICENSE*", "**/third-party/**/LICENSE*"]:
        candidates.update(folder.glob(pattern))
    for path in sorted(candidates):
        if path.is_file() and path.stat().st_size < 512*1024:
            content = path.read_text(encoding="utf-8", errors="replace")
            text.append("\n"+path.name+"\n"+content+"\n")
output = args.output
output.write_text("".join(text), encoding="utf-8")
print("Collected", len(metadata["packages"]), "resolved package notices;", output.stat().st_size, "bytes")
