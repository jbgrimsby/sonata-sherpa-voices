"""Mark the four short interactive speech paths for low-latency Pocket streaming.

NVDA already knows whether speech is typing echo or character/word navigation
at these call sites.  Preserve that semantic information in a private synth
command instead of guessing from the length of the final text.
"""

from contextvars import ContextVar
from functools import wraps

import globalPluginHandler
import speech
import speech.speech as speechModule
import synthDriverHandler
from controlTypes import OutputReason
from speech.commands import SynthCommand
from speech.extensions import filter_speechSequence


_TYPING = ContextVar("sonataTypingEcho", default=False)
_LOW_LATENCY = ContextVar("sonataPocketLowLatency", default=False)


class PocketLowLatencyCommand(SynthCommand):
    """Private marker consumed only by the Sonata synth driver."""

    sonataPocketLowLatency = True

    def __repr__(self):
        return "PocketLowLatencyCommand()"


def _is_sonata_active():
    try:
        return synthDriverHandler.getSynth().name == "sonata_sherpa"
    except Exception:
        return False


def _mark_sequence(sequence):
    if not _LOW_LATENCY.get() or not _is_sonata_active() or not sequence:
        return sequence
    return [PocketLowLatencyCommand(), *sequence]


def _typing_wrapper(original):
    @wraps(original)
    def wrapper(*args, **kwargs):
        token = _TYPING.set(True)
        try:
            return original(*args, **kwargs)
        finally:
            _TYPING.reset(token)

    return wrapper


def _typing_output_wrapper(original):
    @wraps(original)
    def wrapper(*args, **kwargs):
        if not _TYPING.get():
            return original(*args, **kwargs)
        token = _LOW_LATENCY.set(True)
        try:
            return original(*args, **kwargs)
        finally:
            _LOW_LATENCY.reset(token)

    return wrapper


def _text_info_wrapper(original):
    @wraps(original)
    def wrapper(*args, **kwargs):
        unit = kwargs.get("unit", args[3] if len(args) > 3 else None)
        reason = kwargs.get("reason", args[4] if len(args) > 4 else OutputReason.QUERY)
        low_latency = unit in ("character", "word") and reason in (
            OutputReason.CARET,
            OutputReason.QUERY,
        )
        if not low_latency:
            return original(*args, **kwargs)
        token = _LOW_LATENCY.set(True)
        try:
            return original(*args, **kwargs)
        finally:
            _LOW_LATENCY.reset(token)

    return wrapper


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
    def __init__(self):
        super().__init__()
        self._hooks = []
        for owner in (speechModule, speech):
            for name, factory in (
                ("speakTypedCharacters", _typing_wrapper),
                ("speakSpelling", _typing_output_wrapper),
                ("speakText", _typing_output_wrapper),
                ("speakTextInfo", _text_info_wrapper),
            ):
                original = getattr(owner, name, None)
                if original is None:
                    continue
                wrapper = factory(original)
                setattr(owner, name, wrapper)
                self._hooks.append((owner, name, original, wrapper))
        filter_speechSequence.register(_mark_sequence)

    def terminate(self):
        filter_speechSequence.unregister(_mark_sequence)
        for owner, name, original, wrapper in reversed(self._hooks):
            if getattr(owner, name, None) is wrapper:
                setattr(owner, name, original)
        self._hooks.clear()
        super().terminate()
