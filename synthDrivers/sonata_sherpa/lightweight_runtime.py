"""Bounded shared facilities for the separately downloaded lightweight graphs."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import threading
import time

import numpy as np
import onnxruntime as ort
from sonata_lightweight_tts import DATA


def verified_profile(config_path, identity):
    path = Path(config_path).resolve()
    config = json.loads(path.read_text('utf8'))
    spec = DATA[identity]
    if config.get('pipeline') != spec['pipeline'] or config.get('model_revision') != spec['revision']:
        raise ValueError('Unknown lightweight profile revision')
    for name, asset in spec['files'].items():
        target = (path.parent / name).resolve()
        if not target.is_relative_to(path.parent):
            raise ValueError('Lightweight asset escapes model directory')
        with target.open('rb') as source:
            if target.stat().st_size != asset['size'] or hashlib.file_digest(source, 'sha256').hexdigest() != asset['sha256']:
                raise ValueError('Lightweight asset checksum mismatch: ' + name)
    return path.parent, config


def session(path, threads=2):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    return ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])


class Cancelled(Exception):
    pass


@contextmanager
def bounded_run(stopped):
    """One deadline covers all native runs in this utterance, not each stage."""
    options = ort.RunOptions()
    finished, timed_out = threading.Event(), threading.Event()
    deadline = time.monotonic() + 25
    def watch():
        while not finished.wait(.01):
            if stopped() or time.monotonic() >= deadline:
                if not stopped():
                    timed_out.set()
                options.terminate = True
                return
    monitor = threading.Thread(target=watch, name='Lightweight-inference-bound', daemon=True)
    monitor.start()
    def check():
        if stopped():
            raise Cancelled()
        if timed_out.is_set():
            raise TimeoutError('Lightweight inference budget exceeded')
    try:
        check()
        yield options, check
        check()
    except Exception:
        check()
        raise
    finally:
        finished.set()
        monitor.join(timeout=.1)


def samples(value):
    audio = np.asarray(value, np.float32).reshape(-1)
    if not len(audio) or len(audio) > 24000 * 35 or not np.isfinite(audio).all():
        raise ValueError('Invalid or beyond-bound lightweight audio')
    return audio


def pcm(audio):
    return (np.clip(samples(audio), -1, 1) * 32767).astype('<i2').tobytes()
