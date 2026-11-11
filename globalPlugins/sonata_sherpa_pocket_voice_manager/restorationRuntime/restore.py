# coding: utf-8
"""Full Resemble ONNX restoration. Each heavy phase exits before the next loads."""
import argparse
import importlib.abc
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except Exception:
        pass


class NoTorch(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"torch", "torchaudio", "torchvision", "resemble_enhance"}:
            raise ImportError("PyTorch is not part of ONNX restoration")


def bootstrap(args):
    sys.meta_path.insert(0, NoTorch())
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(args.runtime / "deps"), str(args.addon / "libs")]
    for name in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"]:
        os.environ[name] = "2"


def constrain_worker():
    # Worker-only4GiB commit cap and below-normal priority. The manager/NVDA
    # process is never put in this job. Keep the job handle alive until exit.
    import ctypes
    from ctypes import wintypes
    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]
    class IO(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in ["ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount"]]
    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    handle = kernel.GetCurrentProcess()
    kernel.SetPriorityClass(handle, 0x4000)
    kernel.SetProcessAffinityMask(handle, 3 << max(0, (os.cpu_count() or 2) - 2))
    global _memory_job
    _memory_job = kernel.CreateJobObjectW(None, None)
    limits = Extended()
    limits.BasicLimitInformation.LimitFlags = 0x100
    limits.ProcessMemoryLimit = 4 * 1024 ** 3
    if not kernel.SetInformationJobObject(_memory_job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or not kernel.AssignProcessToJobObject(_memory_job, handle):
        raise ctypes.WinError(ctypes.get_last_error())


def verify_dependencies(args):
    import numpy as np
    import scipy
    import onnxruntime as ort
    assets = json.loads((Path(__file__).parent / "assets.json").read_text(encoding="utf-8"))
    if ort.__version__ != assets["onnxruntime"]:
        raise RuntimeError("Unexpected restoration ONNX Runtime version")
    if Path(ort.__file__).resolve().parent != (args.addon / "libs" / "onnxruntime").resolve():
        raise RuntimeError("Restoration did not load Sonata's bundled ONNX Runtime")
    for module, name in [(np, "numpy"), (scipy, "scipy")]:
        expected = next(x["version"] for x in assets["wheels"] if x["name"] == name)
        if module.__version__ != expected or (args.runtime / "deps").resolve() not in Path(module.__file__).resolve().parents:
            raise RuntimeError("Unexpected restoration dependency: " + name)


def prepare(source, work):
    import numpy as np
    import soundfile as sf
    from onnx_dsp import resample_audio
    with sf.SoundFile(str(source)) as handle:
        if handle.frames <= 0 or handle.samplerate <= 0:
            raise ValueError("The recording contains no audio.")
        rate = handle.samplerate
        count = math.ceil(handle.frames * 44100 / rate)
        # Source, denoised parts, decoded features and output; include margin.
        budget = count * 14 + math.ceil(count / 44100) * 80000 + 32 * 1024 ** 2
        if shutil.disk_usage(work).free < budget * 1.25:
            raise RuntimeError("Not enough temporary space for this recording.")
        destination = np.lib.format.open_memmap(work / "input.npy", mode="w+", dtype="float32", shape=(count,))
        # Integer-second block origins retain the rational resampler's phase.
        # One-second guards exceed its sinc support at supported audio rates.
        for offset in range(0, handle.frames, 60 * rate):
            lo, hi = max(0, offset - rate), min(handle.frames, offset + 61 * rate)
            handle.seek(lo)
            audio = handle.read(hi - lo, dtype="float32", always_2d=True)
            audio = audio.mean(axis=1)
            value = resample_audio(audio, rate)
            begin = (offset - lo) * 44100 // rate
            at = offset * 44100 // rate
            length = min(60 * 44100, count - at)
            destination[at:at + length] = value[begin:begin + length]
        destination.flush()
        del destination
    return count


def acoustic(args):
    import numpy as np
    from onnx_dsp import session, denoise_segment, merge, times, mel, MEAN, STD
    work = args.work
    count = prepare(args.input, work)
    audio = np.load(work / "input.npy", mmap_mode="r", allow_pickle=False)
    parts = [{"index": i, "start": start, "samples": min(30 * 44100, count - start), "seed": 231026 + i}
             for i, start in enumerate(range(0, count, 29 * 44100))]
    denoiser = session(args.runtime / "models" / "denoiser_unet_T525_op17.onnx")
    for part in parts:
        wave = np.asarray(audio[part["start"]:part["start"] + part["samples"]])
        chunks = []
        for start in range(0, len(wave), 176400):
            chunk = wave[start:start + 220500]
            scale = max(float(np.max(np.abs(chunk))), 1e-7)
            chunks.append(denoise_segment(np.pad(chunk / scale, (0, 220500 - len(chunk))).astype(np.float32), denoiser) * scale)
        np.save(work / ("denoised-" + str(part["index"]) + ".npy"), merge(chunks, 220500, 176400, len(wave)), allow_pickle=False)
    del denoiser
    encoder = session(args.runtime / "models" / "irmae_encoder_op17.onnx")
    flow = session(args.runtime / "models" / "cfm_step_op17.onnx")
    decoder = session(args.runtime / "models" / "irmae_decoder_op17.onnx")
    timeline = times(64)
    for part in parts:
        wave = np.asarray(audio[part["start"]:part["start"] + part["samples"]])
        scale = max(float(np.max(np.abs(wave))), 1e-7)
        normalized = np.pad(wave / scale, (0, 441))
        normalized /= np.max(np.abs(normalized)) + np.float32(1e-7)
        original_mel = ((mel(normalized) - MEAN) / STD)[None].astype(np.float32)
        clean = np.pad(np.load(work / ("denoised-" + str(part["index"]) + ".npy"), allow_pickle=False) / scale, (0, 441)).astype(np.float32)
        condition = ((mel(clean) - MEAN) / STD)[None].astype(np.float32)
        latent = encoder.run(None, {"mel": original_mel})[0]
        rng = np.random.default_rng(part["seed"])
        psi = (latent * np.float32(3) + rng.standard_normal(latent.shape, dtype=np.float32) * np.float32(.5)).astype(np.float32)
        for t0, t1 in zip(timeline[:-1], timeline[1:]):
            dt = np.float32(t1 - t0)
            first = flow.run(None, {"psi_t": psi, "cond": condition, "t": np.array([t0], np.float32)})[0]
            mid = (psi + dt * first / np.float32(2)).astype(np.float32)
            second = flow.run(None, {"psi_t": mid, "cond": condition, "t": np.array([t0 + (t1 - t0) / 2], np.float32)})[0]
            psi = (psi + dt * second).astype(np.float32)
        features = decoder.run(None, {"z": (psi / np.float32(6)).astype(np.float32)})[0]
        if not np.isfinite(features).all():
            raise ValueError("Restoration generated invalid acoustic features")
        part.update(scale=scale, frames=features.shape[-1])
        np.save(work / ("features-" + str(part["index"]) + ".npy"), features, allow_pickle=False)
        print(json.dumps({"phase": "enhancement", "part": part["index"] + 1, "total": len(parts)}), flush=True)
    (work / "acoustic.json").write_text(json.dumps({"samples": count, "parts": parts}), encoding="utf-8")


def render(args):
    import numpy as np
    import soundfile as sf
    from onnx_dsp import session, feature_window_starts, merge_feature_windows, overlap_offset
    state = json.loads((args.work / "acoustic.json").read_text(encoding="utf-8"))
    vocoder = session(args.runtime / "models" / "vocoder_univnet_T262_op17.onnx")
    output = np.lib.format.open_memmap(args.work / "output.npy", mode="w+", dtype="float32", shape=(state["samples"],))
    output[:] = 0
    previous = None
    for part in state["parts"]:
        features = np.load(args.work / ("features-" + str(part["index"]) + ".npy"), allow_pickle=False)
        frames = part["frames"]
        extra = max(0, 262 - frames)
        starts = feature_window_starts(frames)
        rng = np.random.default_rng(part["seed"])
        rng.standard_normal((1, 64, frames), dtype=np.float32)
        noise = rng.standard_normal((1, 128, frames + extra), dtype=np.float32)
        features = np.pad(features, ((0, 0), (0, 0), (0, extra)))
        chunks = [vocoder.run(None, {"feat": features[..., i:i + 262], "noise": noise[..., i:i + 262]})[0].flatten() for i in starts]
        wave = merge_feature_windows(chunks, starts, frames)[:part["samples"]] * np.float32(part["scale"])
        if len(wave) != part["samples"] or not np.isfinite(wave).all():
            raise ValueError("Restoration generated invalid audio")
        # Same tested one-second mel-envelope alignment/crossfade as the matrix,
        # accumulated into a disk-backed output instead of retaining all chunks.
        length, hop, overlap = 30 * 44100, 29 * 44100, 44100
        padded = np.pad(wave, (0, max(0, length - len(wave))))[:length]
        incoming = np.r_[np.linspace(0, 1, overlap, dtype=np.float32), np.ones(hop, np.float32)]
        outgoing = np.r_[np.ones(hop, np.float32), np.linspace(1, 0, overlap, dtype=np.float32)]
        i = part["index"]
        fade = outgoing if i == 0 else incoming if i == len(state["parts"]) - 1 else incoming * outgoing
        start = part["start"]
        if previous is not None:
            start -= overlap_offset(previous[-overlap:], padded[:overlap])
        lo, hi = max(0, start), min(len(output), start + length)
        output[lo:hi] += (padded * fade)[lo - start:hi - start]
        previous = padded
        print(json.dumps({"phase": "rendering", "part": i + 1, "total": len(state["parts"])}), flush=True)
    output.flush()
    temporary = args.output.with_name(args.output.name + ".part")
    try:
        with sf.SoundFile(str(temporary), mode="w", samplerate=44100, channels=1, format="WAV", subtype="FLOAT") as writer:
            for start in range(0, len(output), 44100 * 30):
                writer.write(output[start:start + 44100 * 30])
        os.replace(temporary, args.output)
    finally:
        temporary.unlink(missing_ok=True)


def probe(args):
    import numpy as np
    from onnx_dsp import session
    folder = args.runtime / "models"
    if args.phase == "probe-render":
        model = session(folder / "vocoder_univnet_T262_op17.onnx")
        checks = [(model, {"feat": np.zeros((1, 160, 262), np.float32), "noise": np.zeros((1, 128, 262), np.float32)})]
    else:
        checks = []
        for filename, inputs in [
            ("denoiser_unet_T525_op17.onnx", {"stft3": np.zeros((1, 3, 841, 525), np.float32)}),
            ("irmae_encoder_op17.onnx", {"mel": np.zeros((1, 128, 4), np.float32)}),
            ("cfm_step_op17.onnx", {"psi_t": np.zeros((1, 64, 4), np.float32), "cond": np.zeros((1, 128, 4), np.float32), "t": np.zeros(1, np.float32)}),
            ("irmae_decoder_op17.onnx", {"z": np.zeros((1, 64, 4), np.float32)})]:
            model = session(folder / filename)
            for value in model.run(None, inputs):
                if not np.isfinite(value).all():
                    raise ValueError("Invalid installation probe output")
            del model
        return
    for model, inputs in checks:
        if not all(np.isfinite(value).all() for value in model.run(None, inputs)):
            raise ValueError("Invalid installation vocoder output")


def child(args, phase, work=None):
    command = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--addon", str(args.addon), "--runtime", str(args.runtime), "--phase", phase]
    if work is not None:
        command += ["--work", str(work), "--input", str(args.input), "--output", str(args.output)]
    subprocess.run(command, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--addon", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--result", type=Path)
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--phase", choices=["acoustic", "render", "probe-acoustic", "probe-render"])
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    result = {"success": False, "backend": "Resemble Enhance ONNX CPU", "pipelineVersion": 20}
    try:
        if args.phase:
            constrain_worker()
            bootstrap(args)
            verify_dependencies(args)
            if args.phase.startswith("probe-"):
                probe(args)
            else:
                {"acoustic": acoustic, "render": render}[args.phase](args)
        elif args.probe:
            child(args, "probe-acoustic")
            child(args, "probe-render")
        else:
            if not args.input or not args.output or not args.result:
                raise ValueError("Input, output and result paths are required")
            # Stdlib-only parent: acoustic ORT allocations disappear on actual
            # process exit before the large vocoder is loaded.
            with tempfile.TemporaryDirectory(prefix="sonata-restore-", dir=args.output.parent) as work:
                child(args, "acoustic", Path(work))
                child(args, "render", Path(work))
            result.update(success=True, sampleRate=44100, output=str(args.output), nfe=64, solver="midpoint", denoiseStrength=1.0, temperature=0.5)
            args.result.write_text(json.dumps(result), encoding="utf-8")
        return 0
    except Exception as error:
        result.update(error=str(error), traceback=traceback.format_exc())
        if args.result:
            args.result.write_text(json.dumps(result), encoding="utf-8")
        print(result["traceback"], flush=True)
        return 22


if __name__ == "__main__":
    raise SystemExit(main())
