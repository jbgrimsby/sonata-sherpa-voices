"""Select native workers before loading any CPU-specialized machine code.

The small probe itself is baseline x64 and checks the complete v3 feature set
and OS AVX state. Missing/failed probes select the generic build, never v3.
No CPU-name heuristics, registry lookup, model changes or user override.
"""
import ctypes
from functools import lru_cache
import logging
from pathlib import Path

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def cpu_profile():
    try:
        probe = ctypes.CDLL(str(Path(__file__).with_name("native_cpu") / "sonata_cpu.dll"))
        probe.sonata_cpu_profile.argtypes = []
        probe.sonata_cpu_profile.restype = ctypes.c_uint32
        return "x86-64-v3" if probe.sonata_cpu_profile() == 3 else "x86-64"
    except (OSError, AttributeError):
        log.warning("Native CPU probe unavailable; selecting baseline x64 runtime", exc_info=True)
        return "x86-64"


def select_runtime(optimized, generic):
    """Resolve one of two trusted package paths; never fall back to unsafe code."""
    path = Path(optimized if cpu_profile() == "x86-64-v3" else generic)
    if not path.is_file():
        raise RuntimeError("The compatible native speech runtime is missing from this package: " + path.name)
    log.debug("Native speech CPU profile %s selected %s", cpu_profile(), path.name)
    return path
