"""Report early native/import errors before the model host opens its pipes."""
import json
from pathlib import Path
import runpy
import sys
import traceback

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))


def main():
    from speech_runtime import initialize
    info = initialize(BASE.parents[1] / "speechRuntime")
    if sys.argv[1:] == ["--check-runtime"]:
        print(json.dumps(info))
        return
    if len(sys.argv) != 4:
        raise RuntimeError("Invalid Sonata helper startup arguments")
    runpy.run_path(str(BASE / "speech_helper.py"), run_name="__main__")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # No argv or local-variable dump: the pipe authentication key is private.
        traceback.print_exc()
        sys.exit(1)
