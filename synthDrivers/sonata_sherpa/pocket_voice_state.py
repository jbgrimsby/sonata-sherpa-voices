"""Import Kyutai Pocket SafeTensors voice states into Sonata's native KV cache."""

import hashlib
import json
import os
import re
import struct
from pathlib import Path

import numpy as np


_CACHE_KEY = re.compile(r"^transformer\.layers\.(\d+)\.self_attn/cache$")
_OFFSET_KEY = re.compile(r"^transformer\.layers\.(\d+)\.self_attn/(?:offset|step)$")
_DTYPES = {
    "F32": np.dtype("<f4"),
    "F16": np.dtype("<f2"),
    "I64": np.dtype("<i8"),
}
_KVC_MAGIC = 0x3143564B
_ORT_FLOAT16 = 10
_ORT_FLOAT32 = 1
_ORT_INT64 = 7


def _read_safetensors(path):
    path = Path(path)
    with path.open("rb") as source:
        raw_size = source.read(8)
        if len(raw_size) != 8:
            raise ValueError("The Pocket voice-state header is incomplete")
        header_size = struct.unpack("<Q", raw_size)[0]
        if header_size <= 0 or header_size > 16 * 1024 * 1024:
            raise ValueError("The Pocket voice-state header is invalid")
        header = json.loads(source.read(header_size))
        data_start = 8 + header_size
        result = {}
        for name, descriptor in header.items():
            if name == "__metadata__":
                continue
            dtype = _DTYPES.get(descriptor.get("dtype"))
            if dtype is None:
                raise ValueError(f"Unsupported Pocket voice-state dtype for {name}")
            start, end = descriptor["data_offsets"]
            source.seek(data_start + int(start))
            payload = source.read(int(end) - int(start))
            tensor = np.frombuffer(payload, dtype=dtype).copy()
            result[name] = tensor.reshape(tuple(int(value) for value in descriptor["shape"]))
        return result


def _state_inputs(model_path):
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    session = onnxruntime.InferenceSession(
        os.fspath(model_path),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    return [(item.type, tuple(item.shape)) for item in session.get_inputs()[2:]]


def _mapped_states(tensors, model_path):
    caches = {}
    offsets = {}
    for name, tensor in tensors.items():
        match = _CACHE_KEY.match(name)
        if match:
            caches[int(match.group(1))] = tensor
            continue
        match = _OFFSET_KEY.match(name)
        if match:
            offsets[int(match.group(1))] = tensor
    layers = sorted(caches)
    if not layers or layers != list(range(len(layers))) or set(layers) != set(offsets):
        raise ValueError("The Pocket voice state has an incomplete transformer layout")

    expected = _state_inputs(model_path)
    if len(expected) != len(layers) * 3:
        raise ValueError("The Pocket voice state does not match this model's layer count")
    states = []
    for layer in layers:
        cache = np.asarray(caches[layer])
        offset = np.asarray(offsets[layer], dtype=np.int64).reshape(1)
        if cache.ndim != 5 or cache.shape[0] != 2 or cache.shape[1] != 1:
            raise ValueError(f"Pocket voice layer {layer} has an unsupported cache shape")
        expected_type, expected_shape = expected[layer * 3]
        if expected_type == "tensor(float)" and len(expected_shape) == 5:
            # Kevin's reference-style graphs keep combined FP32 K/V plus an
            # empty current_end state. The optimized graph splits K/V into two
            # FP16 states. Preserve original values and target layout exactly.
            if (tuple(cache.shape[:2]) != tuple(expected_shape[:2]) or
                    tuple(cache.shape[3:]) != tuple(expected_shape[3:]) or
                    cache.shape[2] > int(expected_shape[2])):
                raise ValueError("The Pocket voice state does not match the model cache dimensions")
            if expected[layer*3+1] != ("tensor(float)", (0,)) or expected[layer*3+2] != ("tensor(int64)", (1,)):
                raise ValueError("The Pocket voice state does not match the standard model layout")
            if not 0 <= int(offset[0]) <= cache.shape[2]:
                raise ValueError("The Pocket voice state has an invalid cache offset")
            value = np.ascontiguousarray(cache, dtype="<f4")
            states.extend(((value.shape, _ORT_FLOAT32, value.tobytes()),
                           ((0,), _ORT_FLOAT32, b""),
                           (offset.shape, _ORT_INT64, offset.astype("<i8").tobytes())))
            continue
        for side in range(2):
            index = layer * 3 + side
            expected_type, expected_shape = expected[index]
            value = np.ascontiguousarray(cache[side].astype(np.float16))
            if expected_type != "tensor(float16)" or len(expected_shape) != 4:
                raise ValueError("The Pocket voice state does not match the model cache type")
            if tuple(value.shape[2:]) != tuple(expected_shape[2:]):
                raise ValueError("The Pocket voice state does not match the model cache dimensions")
            if value.shape[1] > int(expected_shape[1]):
                raise ValueError("The Pocket voice state is longer than the model cache capacity")
            states.append((value.shape, _ORT_FLOAT16, value.tobytes(order="C")))
        expected_type, _ = expected[layer * 3 + 2]
        if expected_type != "tensor(int64)":
            raise ValueError("The Pocket voice state does not match the model offset type")
        states.append((offset.shape, _ORT_INT64, offset.astype("<i8").tobytes()))
    return states


def bounded_conditioning_states(tensors, max_tokens):
    """Retain a causal prompt prefix and matching offsets, not generated audio.

Earlier KV entries cannot depend on later prompt frames. Keep original tensor
data untouched and let the ordinary model-layout validator check the result.
"""
    if not isinstance(max_tokens, int) or max_tokens < 1:
        raise ValueError('Invalid Pocket conditioning prefix')
    result = dict(tensors)
    for name, cache in tensors.items():
        match = _CACHE_KEY.match(name)
        if not match:
            continue
        offset_name = next((key for key in tensors if _OFFSET_KEY.match(key) and
                            _OFFSET_KEY.match(key).group(1) == match.group(1)), None)
        if offset_name is None or cache.ndim != 5:
            raise ValueError('Incomplete Pocket conditioning state')
        offset = np.asarray(tensors[offset_name]).reshape(-1)
        if offset.size != 1 or not 0 <= int(offset[0]) <= cache.shape[2]:
            raise ValueError('Invalid Pocket conditioning offset')
        count = min(int(offset[0]), max_tokens)
        result[name] = cache[:, :, :count].copy()
        result[offset_name] = np.array([count], dtype=np.int64)
    return result


def convert_safetensors_voice(source_path, model_path, destination_path, *, max_tokens=None):
    """Convert one compatible saved Pocket voice state to a native KVC1 cache."""
    tensors = _read_safetensors(source_path)
    if max_tokens is not None:
        tensors = bounded_conditioning_states(tensors, max_tokens)
    states = _mapped_states(tensors, model_path)
    blob = bytearray(struct.pack("<ii", 1, len(states)))
    for shape, tensor_type, payload in states:
        blob.extend(struct.pack("<i", len(shape)))
        blob.extend(struct.pack("<" + "q" * len(shape), *shape))
        blob.extend(struct.pack("<iq", tensor_type, len(payload)))
        blob.extend(payload)
    output = bytearray(struct.pack("<IQ", _KVC_MAGIC, len(blob)))
    output.extend(blob)
    destination = Path(destination_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_bytes(output)
    os.replace(temporary, destination)
    return destination


def validate_native_cache(path, model_path):
    """Validate a converted KVC1 cache against the target Pocket main graph."""
    expected = _state_inputs(model_path)
    payload = memoryview(Path(path).read_bytes())
    if len(payload) < 20:
        return False
    magic, blob_size = struct.unpack_from("<IQ", payload, 0)
    if magic != _KVC_MAGIC or blob_size != len(payload) - 12:
        return False
    position = 12
    current_buffer, state_count = struct.unpack_from("<ii", payload, position)
    position += 8
    if current_buffer not in (0, 1) or state_count != len(expected):
        return False
    for expected_type, expected_shape in expected:
        if position + 4 > len(payload):
            return False
        dimensions = struct.unpack_from("<i", payload, position)[0]
        position += 4
        if dimensions <= 0 or dimensions > 8 or position + dimensions * 8 + 12 > len(payload):
            return False
        shape = struct.unpack_from("<" + "q" * dimensions, payload, position)
        position += dimensions * 8
        tensor_type, byte_count = struct.unpack_from("<iq", payload, position)
        position += 12
        if byte_count < 0 or position + byte_count > len(payload):
            return False
        dtype = {"tensor(float16)": (_ORT_FLOAT16, 2),
                 "tensor(float)": (_ORT_FLOAT32, 4), "tensor(int64)": (_ORT_INT64, 8)}.get(expected_type)
        if dtype is None:
            return False
        required_type, item_bytes = dtype
        if tensor_type != required_type or len(shape) != len(expected_shape):
            return False
        sequence_axis = 2 if len(shape) == 5 else 1 if len(shape) == 4 else None
        if any(d < 0 or (d > int(e) if i == sequence_axis else d != int(e))
               for i, (d, e) in enumerate(zip(shape, expected_shape))):
            return False
        expected_bytes = int(np.prod(shape)) * item_bytes
        if byte_count != expected_bytes:
            return False
        position += byte_count
    return position == len(payload)


def state_identity_embedding(source_path, dimensions):
    """Return a unique non-speech identity used only to key the C++ RAM cache."""
    digest = hashlib.sha256(Path(source_path).read_bytes()).digest()
    raw = (digest * ((int(dimensions) + len(digest) - 1) // len(digest)))[: int(dimensions)]
    values = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 127.5) / 127.5
    return values.reshape(1, 1, int(dimensions))
