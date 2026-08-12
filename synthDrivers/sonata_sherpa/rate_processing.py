"""Shared native-rate and pitch processing for Sonata test81."""

from dataclasses import dataclass
from time import perf_counter

from synthDrivers import _sonic


MODE_HYBRID_20 = "hybrid20"

NATIVE_SPEED_ENGINES = set()
# Every model deliberately generates at native 1x for this measurement build.
# Sonic supplies the complete final rate adjustment, allowing comparable
# rate-50 timing logs without model-specific native acceleration.

_rate_boost = False
_sonic_initialized = False


@dataclass(frozen=True)
class RatePlan:
    mode: str
    requested_rate: int
    requested_pitch: int
    desired_speed: float
    native_speed: float
    sonic_speed: float
    sonic_pitch: float

    @property
    def needs_sonic(self):
        return (
            abs(self.sonic_speed - 1.0) >= 0.001
            or abs(self.sonic_pitch - 1.0) >= 0.001
        )


def set_rate_boost(enabled):
    global _rate_boost
    _rate_boost = bool(enabled)


def _desired_speed(rate):
    rate = max(0.0, min(100.0, float(50 if rate is None else rate)))
    if rate <= 50.0:
        return 0.5 + rate / 100.0
    maximum = 6.0 if _rate_boost else 2.0
    return 1.0 + ((rate - 50.0) / 50.0) * (maximum - 1.0)


def create_plan(rate, pitch, engine):
    desired_speed = _desired_speed(rate)
    pitch = max(0.0, min(100.0, float(50 if pitch is None else pitch)))
    native_speed = 1.0
    if desired_speed > 1.0 and engine in NATIVE_SPEED_ENGINES:
        native_speed = 2.0
    return RatePlan(
        mode=MODE_HYBRID_20,
        requested_rate=int(50 if rate is None else rate),
        requested_pitch=int(pitch),
        desired_speed=desired_speed,
        native_speed=native_speed,
        sonic_speed=desired_speed / native_speed,
        sonic_pitch=0.5 + pitch / 100.0,
    )


def native_rate_value(plan):
    """Convert a 1x-to-2x native factor to the helper's 50-to-100 range."""
    return int(round(50.0 + (plan.native_speed - 1.0) * 50.0))


def pocket_startup_buffer_ms(plan, engine):
    """Return processed audio to accumulate before accelerated Pocket playback."""
    if engine not in {"pocket", "pocket_native"} or plan.desired_speed <= 1.0:
        return 0
    return int(min(900.0, 250.0 + (plan.desired_speed - 1.0) * 350.0))


class StreamingSonicProcessor:
    """Apply independent rate and pitch to one streaming PCM utterance."""

    def __init__(self, sample_rate, plan):
        global _sonic_initialized
        self.plan = plan
        self.sample_rate = int(sample_rate)
        self.input_samples = 0
        self.output_samples = 0
        self.processing_ms = 0.0
        self.first_input_at = None
        self.first_output_at = None
        self.started_at = perf_counter()
        self.stream = None
        if plan.needs_sonic:
            if not _sonic_initialized:
                _sonic.initialize()
                _sonic_initialized = True
            self.stream = _sonic.SonicStream(self.sample_rate, 1)
            self.stream.speed = plan.sonic_speed
            self.stream.pitch = plan.sonic_pitch

    def _read(self):
        if not self.stream or not self.stream.samplesAvailable:
            return b""
        result = bytes(self.stream.readShort())
        self.output_samples += len(result) // 2
        if result and self.first_output_at is None:
            self.first_output_at = perf_counter()
        return result

    def process(self, pcm):
        if not pcm:
            return b""
        if self.first_input_at is None:
            self.first_input_at = perf_counter()
        self.input_samples += len(pcm) // 2
        if self.stream is None:
            if self.first_output_at is None:
                self.first_output_at = perf_counter()
            self.output_samples += len(pcm) // 2
            return pcm
        started = perf_counter()
        from ctypes import c_short

        sample_count = len(pcm) // 2
        samples = (c_short * sample_count).from_buffer_copy(pcm)
        self.stream.writeShort(samples, sample_count)
        result = self._read()
        self.processing_ms += (perf_counter() - started) * 1000.0
        return result

    def finish(self):
        if self.stream is None:
            return b""
        started = perf_counter()
        self.stream.flush()
        result = self._read()
        self.processing_ms += (perf_counter() - started) * 1000.0
        return result

    def diagnostic(self, completed):
        first_output_ms = (
            -1
            if self.first_output_at is None
            else int((self.first_output_at - self.started_at) * 1000)
        )
        return (
            f"mode={self.plan.mode} completed={completed} "
            f"rate={self.plan.requested_rate} pitch={self.plan.requested_pitch} "
            f"desired={self.plan.desired_speed:.3f} "
            f"native={self.plan.native_speed:.3f} "
            f"sonicSpeed={self.plan.sonic_speed:.3f} "
            f"sonicPitch={self.plan.sonic_pitch:.3f} "
            f"firstOutputMs={first_output_ms} sonicCpuMs={int(self.processing_ms)} "
            f"inputMs={int(self.input_samples * 1000 / self.sample_rate)} "
            f"outputMs={int(self.output_samples * 1000 / self.sample_rate)}"
        )
