"""Per-utterance cancellation, including interruptible ONNX calls."""
from contextvars import ContextVar
from threading import Event, Thread

_active = ContextVar('inflect_utterance', default=None)


class Cancelled(Exception):
    pass


def checkpoint():
    current = _active.get()
    if current is not None and current.cancelled():
        raise Cancelled()


class Utterance:
    def __init__(self, check, ort):
        self.check = check or (lambda: False)
        self.options = ort.RunOptions()
        self.stopped = Event()
        self.latched = Event()

    def cancelled(self):
        if self.check():
            self.latched.set()
        return self.latched.is_set()

    def _watch(self):
        while not self.stopped.wait(.01):
            if self.cancelled():
                self.options.terminate = True
                return

    def __enter__(self):
        self.token = _active.set(self)
        self.worker = Thread(target=self._watch, name='Inflect cancellation', daemon=True)
        self.worker.start()
        return self

    def run(self, session, inputs):
        checkpoint()
        try:
            result = session.run(None, inputs, self.options)
        except Exception:
            if self.cancelled():
                raise Cancelled() from None
            raise
        checkpoint()
        return result

    def __exit__(self, *args):
        self.stopped.set()
        self.worker.join()
        _active.reset(self.token)
