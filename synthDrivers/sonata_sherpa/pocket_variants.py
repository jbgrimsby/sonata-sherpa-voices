"""Shared English size definitions and fingerprinted bank-only conversion.

No recordings are speakers. The main April bank is the source of truth; derived
conditioning and native KV states live below a hidden per-bank directory.
"""
import hashlib
import base64
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import uuid

PUBLIC_REVISION = "a7056f505a4a8ca72d8b5fb1440071d6f1a35739"
TOKENIZER_REVISION = "08ffc58775e62aad9409511b9591c9af626270f3"
TOKENIZER_SHA256 = "d461765ae179566678c93091c5fa6f2984c31bbe990bf1aa62d92c64d91bc3f6"
VERIFIED_ENCODER_SHA256 = "b56b98a160e880bba760c0f39406378b0e01473b648f58703f8c49ebbc5bafe8"
SMALL_VARIANTS = {
    "small": {"name": "Small", "bundle": "english_7m_2026-10", "width": 224,
              "sha256": "aea704a2989277c1a700abc16fb1442cb6baa2fa9ad32251ef7a5f91e4eb7d58", "bytes": 66482920},
    "very-small": {"name": "Very small", "bundle": "english_2m_2026-10", "width": 112,
                   "sha256": "74b5fcec78f552580d54010029275beff2e2767596b780dcd3bc022beacfcc8c", "bytes": 46713080},
}

# Rafael's original source WAV currently fails to download. Preserve the real
# upstream identity using its exact, checkpoint-specific saved states instead
# of inventing an embedding or substituting another speaker. Only this verified
# factory state takes this route; arbitrary legacy states remain unsupported by
# the bank-only projection converter.
FACTORY_STATE_SHA256 = "295cd742bd223d2b4ec92b830c97ce2d68a64b71f475ce38ec88f38ee7930cad"
FACTORY_SMALL_STATES = {
    SMALL_VARIANTS["small"]["sha256"]: "38079f16b19f64c67856d32d02887913dc0b465472b46d834b741d8dd740c9bf",
    SMALL_VARIANTS["very-small"]["sha256"]: "d22232d05385ebf947e5fafa4a089ee23336b2960a7cac135f8779830a32afb2",
}


def file_hash(path):
    with Path(filesystem_path(path)).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def companion_directory(bank):
    bank = Path(bank).absolute()
    identity = hashlib.sha256(os.path.normcase(str(bank)).encode("utf-8")).hexdigest()[:32]
    return bank.parent / ".sonata-pocket-variants" / identity


_filesystem_spec = importlib.util.spec_from_file_location(
    '_sonata_pocket_filesystem', Path(__file__).resolve().parents[2]/'libs/sonata_filesystem.py')
_filesystem = importlib.util.module_from_spec(_filesystem_spec)
_filesystem_spec.loader.exec_module(_filesystem)
# Preserve the existing public API and fingerprint identity while sharing the
# same IO rule with whole-model and unused shared-data removal.
filesystem_path = _filesystem.filesystem_path


def remove_companions(bank):
    """Remove only generated companions belonging to this exact bank pathname."""
    directory = companion_directory(bank)
    expected_parent = Path(bank).absolute().parent.resolve()/".sonata-pocket-variants"
    if directory.is_symlink() or directory.resolve().parent != expected_parent:
        raise ValueError("Pocket companion cleanup must remain inside this bank's generated directory")
    if directory.exists():
        # rmtree must enumerate/remove children with the extended prefix too;
        # otherwise >260-character Rust KV filenames can be skipped as missing
        # and leave rmdir to fail with Windows error145 (directory not empty).
        shutil.rmtree(filesystem_path(directory))


def _varint(data, position):
    result = 0
    for shift in range(0, 70, 7):
        if position >= len(data):
            raise ValueError("Truncated ONNX field")
        value = data[position]
        position += 1
        result |= (value & 127) << shift
        if value < 128:
            return result, position
    raise ValueError("Invalid ONNX integer")


def _fields(data):
    position = 0
    while position < len(data):
        tag, position = _varint(data, position)
        wire, number = tag & 7, tag >> 3
        if not number:
            raise ValueError("Invalid ONNX field tag")
        if wire == 0:
            value, position = _varint(data, position)
        elif wire in (1, 2, 5):
            if wire == 2:
                length, position = _varint(data, position)
            else:
                length = 8 if wire == 1 else 4
            if position + length > len(data):
                raise ValueError("Truncated ONNX data")
            value = data[position:position+length]
            position += length
        else:
            raise ValueError("Unsupported ONNX wire type")
        yield number, wire, value


def source_projection(encoder, *, expected_sha256=VERIFIED_ENCODER_SHA256):
    """Read the verified encoder's final linear initializer without shipping ONNX."""
    import numpy as np
    if expected_sha256 not in (VERIFIED_ENCODER_SHA256,'66b287be9e7851250ae71c9f6cf85c150ba689ef565e77ff34cb92ee5a81ac9f') or file_hash(encoder) != expected_sha256:
        raise ValueError("This Pocket encoder has not been verified for shared-bank conversion")
    data = memoryview(Path(encoder).read_bytes())
    graphs = [value for number, wire, value in _fields(data) if number == 7 and wire == 2]
    if len(graphs) != 1:
        raise ValueError("Invalid Pocket encoder graph")
    nodes, tensors = [], []
    for number, wire, value in _fields(graphs[0]):
        if number == 1 and wire == 2:
            nodes.append(value)
        elif number == 5 and wire == 2:
            tensors.append(value)
    final = {}
    for number, wire, value in _fields(nodes[-1]):
        if wire == 2:
            final.setdefault(number, []).append(bytes(value).decode("utf-8"))
    if final.get(4) != ["MatMul"] or final.get(2) != ["conditioning"] or len(final.get(1, [])) != 2:
        raise ValueError("Unsupported Pocket encoder output")
    for tensor in tensors:
        fields = list(_fields(tensor))
        name = next((bytes(v).decode("utf-8") for n, w, v in fields if n == 8 and w == 2), "")
        if name != final[1][1]:
            continue
        dimensions = []
        for number, wire, value in fields:
            if number != 1:
                continue
            if wire == 0:
                dimensions.append(value)
            elif wire == 2:
                position = 0
                while position < len(value):
                    dimension, position = _varint(value, position)
                    dimensions.append(dimension)
        dtype = next(v for n, w, v in fields if n == 2 and w == 0)
        raw = next((v for n, w, v in fields if n == 9 and w == 2), None)
        if raw is None:
            raw = b"".join(bytes(v) for n, w, v in fields if n == 4 and w in (2, 5))
        if dtype != 1 or dimensions != [32, 1024] or len(raw) != 32*1024*4:
            raise ValueError("Unsupported Pocket speaker projection")
        return np.frombuffer(raw, dtype="<f4").reshape(32, 1024).copy()
    raise ValueError("Pocket speaker projection missing")


def tensor_from_safetensors(path, name):
    import numpy as np
    with Path(filesystem_path(path)).open("rb") as stream:
        raw = stream.read(8)
        if len(raw) != 8:
            raise ValueError("Truncated Pocket tensor header")
        length, = struct.unpack("<Q", raw)
        if not 0 < length <= 16*1024*1024:
            raise ValueError("Invalid Pocket tensor header")
        header = json.loads(stream.read(length))
        entry = header[name]
        start, end = entry["data_offsets"]
        shape = entry["shape"]
        if entry["dtype"] != "F32" or any(not isinstance(x, int) or x < 0 for x in shape):
            raise ValueError("Expected an FP32 Pocket tensor")
        if start < 0 or end < start or end-start != int(np.prod(shape))*4 or end > 128*1024*1024:
            raise ValueError("Invalid Pocket tensor range")
        stream.seek(8+length+start)
        payload = stream.read(end-start)
        if len(payload) != end-start:
            raise ValueError("Truncated Pocket tensor")
    return np.frombuffer(payload, dtype="<f4").reshape(shape).copy(), header.get("__metadata__", {})


def write_conditioning(path, conditioning, metadata):
    import numpy as np
    value = np.ascontiguousarray(conditioning, dtype="<f4")
    raw = value.tobytes()
    header = {"__metadata__": metadata,
              "emb": {"dtype": "F32", "shape": list(value.shape), "data_offsets": [0, len(raw)]}}
    encoded = json.dumps(header, separators=(",", ":")).encode("utf-8")
    encoded += b" "*((-len(encoded)) % 8)
    # NVDA's executable is not necessarily long-path-aware. Use the existing
    # filesystem IO rule,without changing cache identities or bank filenames.
    path = Path(filesystem_path(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        with temporary.open("xb") as out:
            out.write(struct.pack("<Q", len(encoded)))
            out.write(encoded)
            out.write(raw)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def native_conditioning(bank, model_hash, width):
    """Verified migrated payload;no dependency on a discarded April encoder."""
    import numpy as np
    bank=Path(bank);sidecar=bank.with_suffix('.pocket-voice.json')
    if not sidecar.exists():return None
    if sidecar.is_symlink()or sidecar.stat().st_size>2*1024**2:raise ValueError('Invalid Pocket bank metadata')
    metadata=json.loads(sidecar.read_text('utf8'))
    if not isinstance(metadata,dict):raise ValueError('Invalid Pocket bank metadata object')
    if 'pocket_bank_upgrade'in metadata and'pocket_native_conditioning'in metadata:raise ValueError('Ambiguous native Pocket bank metadata')
    direct='pocket_native_conditioning'in metadata
    record=metadata.get('pocket_native_conditioning')if direct else metadata.get('pocket_bank_upgrade')
    if record is None:return None
    if (not isinstance(record,dict)or record.get('revision')!=1 or record.get('source_bundle')!=('recording'if direct else'english_2026-04') or metadata.get('target_bundle')!='en-wer-rl-6l-202610'
        or record.get('bank_sha256')!=file_hash(bank)):raise ValueError('Migrated Pocket bank identity mismatch')
    size=next((k for k,v in SMALL_VARIANTS.items()if v['sha256']==model_hash and v['width']==width),None)
    native=record.get('native_variants')
    if not isinstance(native,dict):raise ValueError('Missing native Small variant table')
    row=native.get(size,{})
    if not isinstance(row,dict):raise ValueError('Invalid native Small variant descriptor')
    count=row.get('frames')
    if size is None or row.get('model_sha256')!=model_hash or row.get('width')!=width or type(count)is not int or not 1<=count<=375:raise ValueError('Missing verified native Small conditioning')
    data=row.get('data')
    if not isinstance(data,str)or len(data)>1024**2:raise ValueError('Invalid native Small conditioning size')
    try:payload=base64.b64decode(data,validate=True)
    except(ValueError,TypeError)as error:raise ValueError('Invalid native Small conditioning encoding')from error
    if len(payload)!=count*width*4 or hashlib.sha256(payload).hexdigest()!=row.get('sha256'):raise ValueError('Native Small conditioning checksum mismatch')
    value=np.frombuffer(payload,dtype='<f4').reshape(1,count,width)
    if not np.isfinite(value).all():raise ValueError('Nonfinite native Small conditioning')
    return value,row['sha256']


class BankConverter:
    def __init__(self, encoder, checkpoint, width, expected_checkpoint):
        self.checkpoint = Path(checkpoint)
        self.model_hash = file_hash(checkpoint)
        if self.model_hash != expected_checkpoint:
            raise ValueError("Pocket small model checksum does not match the installed variant")
        self.encoder = Path(encoder)
        self.width = width
        self._inverse = None
        self._projection = None
        self.target, _ = tensor_from_safetensors(checkpoint, "flow_lm.speaker_proj_weight")
        import numpy as np
        if self.target.shape != (width, 32) or not np.isfinite(self.target).all() or np.linalg.matrix_rank(self.target) != 32:
            raise ValueError("Invalid target Pocket speaker projection")

    def convert(self, bank):
        import numpy as np
        bank = Path(bank).absolute()
        if bank.suffix.lower() not in {".npy", ".safetensors"}:
            raise ValueError("Recordings are not Pocket speaker banks")
        source_hash = file_hash(bank)
        native=native_conditioning(bank,self.model_hash,self.width)
        if native is not None:
            value,payload_hash=native
            output=companion_directory(bank)/f'{self.model_hash}-{source_hash[:24]}-native-v1.safetensors'
            expected=dict(source_bank_sha256=source_hash,target_model_sha256=self.model_hash,native_payload_sha256=payload_hash,conversion='native-small-upgrade-v1')
            if Path(filesystem_path(output)).exists():
                try:
                    old,meta=tensor_from_safetensors(output,'emb')
                    if meta==expected and np.array_equal(old,value):return output
                except(ValueError,KeyError,OSError,TypeError):pass
            write_conditioning(output,value,expected)
            return output
        sidecar=bank.with_suffix('.pocket-voice.json')
        window_hash=file_hash(sidecar)if sidecar.is_file()else None
        def unchanged_windows():
            current=file_hash(sidecar)if sidecar.is_file()else None
            if current!=window_hash:raise ValueError('Pocket reference metadata changed during conversion; retry')
        window_path=Path(__file__).resolve().parents[2]/'libs/sonata_pocket_reference_windows.py'
        spec=importlib.util.spec_from_file_location('_sonata_reference_windows',window_path)
        windows=importlib.util.module_from_spec(spec);spec.loader.exec_module(windows)
        small_frames=windows.small_frames(bank,source_hash)
        independent_small=windows.independent_small(bank,source_hash)
        unchanged_windows()
        if independent_small is not None and independent_small[0].shape[1]!=small_frames:
            raise ValueError('Pocket short reference changed during conversion; retry')
        output = companion_directory(bank) / f"{self.model_hash}-{source_hash[:24]}.safetensors"
        if small_frames is not None:
            output=output.with_name(output.stem+f'-quiet-prefix-v1-{small_frames}'+output.suffix)
        if independent_small is not None:
            output=output.with_name(output.stem+'-speech-v2-'+independent_small[1][:24]+output.suffix)
        if source_hash == FACTORY_STATE_SHA256 and self.model_hash in FACTORY_SMALL_STATES and small_frames is None:
            expected_hash = FACTORY_SMALL_STATES[self.model_hash]
            factory = Path(__file__).resolve().parents[2] / "resources/pocket_starters/rafael-states" / (self.model_hash + ".safetensors")
            if file_hash(factory) != expected_hash:
                raise ValueError("The matching Pocket factory voice state is missing or corrupt")
            if not Path(filesystem_path(output)).is_file() or file_hash(output) != expected_hash:
                io_output=Path(filesystem_path(output))
                io_output.parent.mkdir(parents=True, exist_ok=True)
                temporary = io_output.with_name(output.name + "." + uuid.uuid4().hex + ".tmp")
                try:
                    shutil.copyfile(factory, temporary)
                    os.replace(temporary, io_output)
                finally:
                    temporary.unlink(missing_ok=True)
            return output
        expected = {"source_bank_sha256": source_hash, "target_model_sha256": self.model_hash,
                    "conversion": "verified_april_latents_then_target_speaker_projection"}
        if small_frames is not None:expected['quiet_prefix_frames']=str(small_frames)
        if independent_small is not None:expected['independent_small_sha256']=independent_small[1]
        if Path(filesystem_path(output)).is_file():
            try:
                value, metadata = tensor_from_safetensors(output, "emb")
                if metadata == expected and value.ndim == 3 and value.shape[0] == 1 and value.shape[1] > 0 and value.shape[2] == self.width and np.isfinite(value).all():
                    unchanged_windows()
                    return output
            except (ValueError, KeyError, OSError, TypeError):
                pass
        if bank.suffix.lower() == ".npy":
            value = np.load(bank, allow_pickle=False)
        else:
            try:
                value, _ = tensor_from_safetensors(bank, "emb")
            except (KeyError, ValueError) as error:
                raise ValueError("This legacy saved-state bank needs rebuilding from its source recording before Small or Very small can use it; Big remains supported") from error
        if value.dtype != np.dtype("float32") or value.ndim != 3 or value.shape[0] != 1 or not 0 < value.shape[1] <= 10000 or value.shape[2] != 1024 or not np.isfinite(value).all():
            raise ValueError("Expected a finite FP32 April Pocket embedding [1, time, 1024]")
        if small_frames is not None:
            if small_frames>value.shape[1]:raise ValueError('Small reference exceeds the saved bank')
            value=independent_small[0]if independent_small is not None else value[:,:small_frames,:]
        if self._inverse is None:
            self._projection = source_projection(self.encoder).astype(np.float64)
            u, singular, vt = np.linalg.svd(self._projection, full_matrices=False)
            if np.count_nonzero(singular > singular[0]*1e-12) != 32:
                raise ValueError("The source speaker projection is not invertible")
            self._inverse = (vt.T/singular) @ u.T
        latent = value.astype(np.float64) @ self._inverse
        scale = float(np.linalg.norm(value))
        if not scale or np.linalg.norm(latent @ self._projection-value)/scale > 2e-4:
            raise ValueError("This bank does not match the verified April Pocket encoder")
        converted = (latent @ self.target.astype(np.float64).T).astype("<f4")
        if file_hash(bank) != source_hash:
            raise ValueError("Pocket bank changed during conversion; retry the operation")
        unchanged_windows()
        write_conditioning(output, converted, expected)
        return output
