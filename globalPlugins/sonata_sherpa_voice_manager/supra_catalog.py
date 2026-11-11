"""Dormant Supra contract. Not offered until upstream hosting is verified.

To enable: add an entry with supra_native=True and these pinned files to the
normal catalog, filling actual immutable URLs and the exact hosted revision.
If upstream changes graphs, revalidate them before replacing these hashes.
No placeholder URLs, downloaded Python or model redistribution in the add-on.
"""
from copy import deepcopy

SUPRA_PENDING = {
    'id':'supra-1m-en-us', 'name':'SupraTTS 1.0 Preview English',
    'engine':'SupraTTS', 'language':'English', 'lang':'en-us',
    'quality':'FP32 24 kHz', 'speakers':1, 'supra_native':True,
    'url':'https://huggingface.co/SupraLabs/SupraTTS-1.0-Preview',
    'source':'SupraLabs; ONNX conversion by Jim Grimsby Jr. with ChatGPT assistance',
    'license':'MIT model/runtime; Apache-2.0 pronunciation data',
    'required_components':{'supra_onnx':1},
    'required_files': {'duration.onnx':28396, 'token.onnx':670337,
                       'frame.onnx':1102262, 'decoder.onnx':2369403,
                       'tilt.npy':528, 'config.json':477, 'LICENSE':1416},
    'files': [
        {'path':'duration.onnx','sha256':'e4a6af2db0a6f04e0aaac74cee8cf279b2bce6866595c99c6e127538a0487417'},
        {'path':'token.onnx','sha256':'fdaf2e6ef97d2e3d8b5b603e7272f4c1584d759398d6d42771aefa0aaf98b088'},
        {'path':'frame.onnx','sha256':'dfb7fe4a77244af241735a68dcb0d871aa09c24f22c7cbb858a9404268b7a5ab'},
        {'path':'decoder.onnx','sha256':'7acad68cacc168a4d383210da133e383a7440a80477ecffde3c139e4de3a36ab'},
        {'path':'tilt.npy','sha256':'4e6e224a262c9b6cf055a59b8f994b1c02654003d0b5025843538efe6e2c5275'},
        {'path':'config.json','sha256':'83eb7fcb39b785f55c93f75ff339c9759dca8e895b74fb81a7216a40415ebd42'},
        {'path':'LICENSE','sha256':'49fcf840337ea69fbe6cda104915a7382e5a1bce86bfdd8462a911befeff95b9'},
    ],
}


def local_test_entry(directory):
    """Explicit local QA only: same normal installer, no public catalog entry."""
    from pathlib import Path
    directory = Path(directory).resolve()
    result = deepcopy(SUPRA_PENDING)
    result['model_revision'] = '80a6b0bd-supra-onnx-fp32-v1'
    for asset in result['files']:
        asset['url'] = (directory/asset['path']).as_uri()
    return result
