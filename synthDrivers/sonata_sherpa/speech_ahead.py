"""One bounded future utterance; playback/index ownership stays with NVDA."""
import asyncio
from collections import deque
from contextlib import suppress
from contextvars import ContextVar
import threading
from time import perf_counter

MAX_TEXT = 768
MAX_BYTES = 4 * 1024 * 1024
_budget = ContextVar("sonata_ahead_budget", default=None)
_locks = {}
_states = set()


class AheadLimitError(RuntimeError):
    pass


class Budget:
    def __init__(self):
        self.lock = threading.Lock()
        self.speculative = True
        self.exceeded = False
        self.received = 0

    def accept(self, size):
        with self.lock:
            if self.exceeded:
                return False
            if not self.speculative:
                return True
            self.received += size
            if self.received > MAX_BYTES:
                self.exceeded = True
                return False
            return True

    def activate(self):
        with self.lock:
            self.speculative = False
            return not self.exceeded


def current_budget():
    return _budget.get()


def busy():
    return bool(_states) or any(lock.locked() for lock in _locks.values())


async def _load_owned(voice, executor):
    loading = asyncio.ensure_future(executor(voice.load))
    try:
        await asyncio.shield(loading)
    except asyncio.CancelledError:
        # Repeated navigation/cancel must not release the model lock while an
        # uncancellable native constructor is still running in its thread.
        while not loading.done():
            try:
                await asyncio.shield(loading)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        with suppress(Exception):
            loading.result()
        raise


async def serialized_stream(provider, executor, is_valid=None):
    loop = asyncio.get_running_loop()
    lock = _locks.setdefault(loop, asyncio.Lock())
    async with lock:
        # Keep the event loop responsive during a model switch. A cancelled
        # executor load must finish before another request can own the helper.
        await _load_owned(provider.speech_options.voice, executor)
        if is_valid is not None and not is_valid():
            return
        stream = await provider.generate_audio()
        try:
            async for chunk in stream:
                yield chunk
        finally:
            await stream.aclose()


async def initialize_voice(voice, executor):
    loop = asyncio.get_running_loop()
    async with _locks.setdefault(loop, asyncio.Lock()):
        await _load_owned(voice, executor)


class AheadAudio:
    def __init__(self, provider, executor, epoch, epoch_now, diagnostic):
        self.provider, self.executor = provider, executor
        self.epoch, self.epoch_now = epoch, epoch_now
        self.diagnostic = diagnostic
        self.budget = Budget()
        self.chunks = deque()
        self.changed = asyncio.Event()
        self.done = False
        self.error = None
        self.bytes = 0
        self.first_audio_at = None
        self.started_at = perf_counter()
        self.closing = False
        self.job = asyncio.create_task(self._generate())
        _states.add(self)
        self.job.add_done_callback(lambda task: _states.discard(self))

    async def wait_metadata(self):
        while not hasattr(self.provider.speech_options.voice, "sample_rate") and not self.done:
            self.changed.clear()
            await self.changed.wait()
        if not hasattr(self.provider.speech_options.voice, "sample_rate") and self.error:
            raise self.error

    async def _generate(self):
        token = _budget.set(self.budget)
        stream = serialized_stream(self.provider, self.executor,
                                   lambda: self.epoch == self.epoch_now())
        try:
            if self.epoch != self.epoch_now():
                return
            async for chunk in stream:
                if self.epoch != self.epoch_now():
                    return
                # Transport also enforces this before queueing received PCM.
                # This local check covers non-transport providers/test seams.
                self.bytes += len(chunk)
                if self.budget.speculative and self.bytes > MAX_BYTES:
                    self.budget.exceeded = True
                    raise AheadLimitError("Future speech exceeded its PCM budget")
                if chunk and self.first_audio_at is None:
                    self.first_audio_at = perf_counter()
                    self.diagnostic("first_audio", int((self.first_audio_at - self.started_at) * 1000))
                self.chunks.append(chunk)
                self.changed.set()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.error = error
        finally:
            await stream.aclose()
            _budget.reset(token)
            self.done = True
            self.changed.set()

    async def stream(self):
        valid = self.budget.activate() and self.epoch == self.epoch_now()
        if not valid:
            await self.close()
            self.diagnostic("discarded", 0)
            fresh = serialized_stream(self.provider, self.executor)
            try:
                async for chunk in fresh:
                    yield chunk
            finally:
                await fresh.aclose()
            return
        self.diagnostic("used", int((perf_counter() - self.first_audio_at) * 1000)
                        if self.first_audio_at else -1)
        try:
            while True:
                while self.chunks:
                    yield self.chunks.popleft()
                if self.done:
                    if self.error is not None:
                        raise self.error
                    return
                self.changed.clear()
                await self.changed.wait()
        finally:
            await self.close()

    async def close(self):
        if not self.job.done() and not self.closing:
            self.closing = True
            self.job.cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.shield(self.job)
        self.chunks.clear()
        _states.discard(self)
