# coding: utf-8

# This file is covered by the GNU General Public License.

"""Temporary helper-side access to NVDA's bundled eSpeak NG engine."""

import ctypes
from ctypes import (
    CFUNCTYPE,
    POINTER,
    Structure,
    Union,
    byref,
    c_char,
    c_char_p,
    c_int,
    c_size_t,
    c_uint,
    c_void_p,
)
from espeak_runtime import EspeakClient


_AUDIO_OUTPUT_SYNCHRONOUS = 2
_INITIALIZE_DONT_EXIT = 0x8000
_CHARS_UTF8 = 1
_RATE = 1
_VOLUME = 2
_PITCH = 3
_CALLBACK_CONTINUE = 0
_CALLBACK_ABORT = 1


class _EventId(Union):
    _fields_ = [
        ("number", c_int),
        ("name", c_char_p),
        ("string", c_char * 8),
    ]


class _Event(Structure):
    _fields_ = [
        ("type", c_int),
        ("unique_identifier", c_uint),
        ("text_position", c_int),
        ("length", c_int),
        ("audio_position", c_int),
        ("sample", c_int),
        ("user_data", c_void_p),
        ("id", _EventId),
    ]


_Callback = CFUNCTYPE(c_int, c_void_p, c_int, POINTER(_Event))


def synthesize(
    text,
    language,
    dll_path,
    data_parent,
    emit_audio,
    cancel_check,
    volume=100,
    silence_ms=0,
):
    """Generate one eSpeak utterance and release the native engine afterward."""
    callback_error = []

    @_Callback
    def on_audio(wav_pointer, sample_count, _events):
        try:
            if cancel_check():
                return _CALLBACK_ABORT
            if wav_pointer and sample_count > 0:
                emit_audio(ctypes.string_at(wav_pointer, sample_count * 2))
            return _CALLBACK_CONTINUE
        except Exception as error:
            callback_error.append(error)
            return _CALLBACK_ABORT

    # Audio parameters and callbacks have a separate identity from G2P state.
    with EspeakClient(dll_path, data_parent, language or "en",
                      fallback=True, purpose="audio") as client:
        with client.operation() as library:
            library.espeak_SetSynthCallback.argtypes = (_Callback,)
            library.espeak_SetSynthCallback.restype = None
            library.espeak_SetVoiceByName.argtypes = (c_char_p,)
            library.espeak_SetVoiceByName.restype = c_int
            library.espeak_SetParameter.argtypes = (c_int, c_int, c_int)
            library.espeak_SetParameter.restype = c_int
            library.espeak_Synth.argtypes = (
                c_void_p,
                c_size_t,
                c_uint,
                c_int,
                c_uint,
                c_uint,
                POINTER(c_uint),
                c_void_p,
            )
            library.espeak_Synth.restype = c_int
            library.espeak_Synchronize.argtypes = ()
            library.espeak_Synchronize.restype = c_int
            library.espeak_SetSynthCallback(on_audio)
            try:
                # Sonata's normal Sonic stage applies the final user rate and pitch.
                # Generate a stable native utterance here to avoid double processing.
                if library.espeak_SetParameter(_RATE, 175, 0) != 0:
                    raise RuntimeError("eSpeak rejected the native rate")
                if library.espeak_SetParameter(_PITCH, 50, 0) != 0:
                    raise RuntimeError("eSpeak rejected the native pitch")
                espeak_volume = max(0, min(200, int(volume if volume is not None else 100)))
                if library.espeak_SetParameter(_VOLUME, espeak_volume, 0) != 0:
                    raise RuntimeError("eSpeak rejected the volume")

                encoded = str(text).encode("utf-8", errors="ignore")
                unique_identifier = c_uint()
                result = library.espeak_Synth(
                    encoded,
                    len(encoded) + 1,
                    0,
                    1,
                    0,
                    _CHARS_UTF8,
                    byref(unique_identifier),
                    None,
                )
                if result != 0 and not cancel_check():
                    raise RuntimeError(f"eSpeak synthesis failed with code {result}")
                library.espeak_Synchronize()
                if callback_error:
                    raise callback_error[0]
                if silence_ms and not cancel_check():
                    emit_audio(bytes(int(client.sample_rate * int(silence_ms) / 1000.0) * 2))
                return client.sample_rate
            finally:
                # No Python callback may remain installed beyond this call.
                library.espeak_SetSynthCallback(_Callback())
