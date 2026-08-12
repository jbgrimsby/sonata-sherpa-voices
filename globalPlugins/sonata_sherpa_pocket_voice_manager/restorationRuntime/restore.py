# coding: utf-8
import argparse
import json
import sys
import os
import traceback
import pathlib
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--result", required=True)
    args = parser.parse_args()
    result = {"success": False, "backend": "Resemble Enhance"}
    try:
        import numpy as np
        import soundfile as sf
        import torch
        from resemble_enhance.enhancer.download import download
        from resemble_enhance.enhancer.enhancer import Enhancer
        from resemble_enhance.enhancer.hparams import HParams
        from resemble_enhance.inference import inference

        device = "cuda" if torch.cuda.is_available() else "cpu"
        run_dir = download(Path(os.environ["SONATA_RESEMBLE_MODEL_DIR"]))
        # The published hparams.yaml was serialized on Linux and contains an
        # OmegaConf pathlib.PosixPath tag. Windows pathlib deliberately refuses
        # to instantiate PosixPath. Alias only while loading that trusted model
        # configuration, then restore pathlib immediately.
        original_posix_path = pathlib.PosixPath
        try:
            pathlib.PosixPath = pathlib.WindowsPath
            hp = HParams.load(run_dir)
        finally:
            pathlib.PosixPath = original_posix_path
        model = Enhancer(hp)
        state_path = run_dir / "ds" / "G" / "default" / "mp_rank_00_model_states.pt"
        state = torch.load(state_path, map_location="cpu")["module"]
        model.load_state_dict(state)
        model.eval().to(device)
        # Full Resemble pipeline: its internal denoiser plus perceptual enhancer.
        model.configurate_(nfe=64, solver="midpoint", lambd=1.0, tau=0.5)
        # Decode locally through libsndfile instead of torchaudio's optional
        # Windows media backends, which may shell out to a missing ffmpeg binary.
        audio, sr = sf.read(args.input, dtype="float32", always_2d=True)
        wav = torch.from_numpy(np.asarray(audio.mean(axis=1), dtype=np.float32))
        enhanced, out_sr = inference(model=model, dwav=wav, sr=sr, device=device)
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        # Torchaudio 2.9 routes WAV output through optional TorchCodec. We do
        # not need a multimedia codec stack to write a plain WAV file, and
        # SoundFile/libsndfile is already used successfully for input above.
        restored_audio = enhanced.detach().cpu().numpy().astype(np.float32, copy=False)
        sf.write(args.output, restored_audio, int(out_sr), format="WAV", subtype="FLOAT")
        result.update(success=True, output=args.output, sampleRate=out_sr, device=device,
                      nfe=64, solver="midpoint", denoiseStrength=1.0, temperature=0.5)
        code = 0
    except Exception as error:
        result.update(error=str(error), traceback=traceback.format_exc())
        code = 22
    try:
        with open(args.result, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
    except Exception:
        traceback.print_exc()
    if not result.get("success"):
        print(result.get("traceback") or result.get("error") or "Unknown Resemble Enhance error", flush=True)
    return code

if __name__ == "__main__":
    raise SystemExit(main())
