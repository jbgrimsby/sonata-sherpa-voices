"""NVDA eSpeak phonemes for Piper, Lithuanian, Paradis and Vaniq.

Lifetime, data isolation and per-operation voice ownership are shared with the
other helper frontends, not independently initialized or terminated here.
"""
import ctypes
from pathlib import Path
import threading
import re
import unicodedata

from espeak_runtime import EspeakClient

ESPEAK_DATA_DIR = ""
# Compatibility for the Lithuanian dictionary/cache's wider transaction.
ESPEAK_LOCK = threading.RLock()


class EspeakPhonemizer:
    def __init__(self, espeak_data_dir):
        data = Path(espeak_data_dir)
        self._client = EspeakClient(data.parent / "espeak.dll", data.parent)

    def close(self):
        self._client.close()

    def operation(self, voice=None):
        return self._client.operation(voice)

    def phonemize(self, voice, text, vowel_clusters=None, *, separate_ellipsis_clauses=False):
        with self.operation(voice) as dll:
            storage = ctypes.create_string_buffer(str(text).encode("utf-8") + b"\0")
            pointer = ctypes.c_void_p(ctypes.addressof(storage))
            result = []
            sentence = []
            pending_word_break = False
            terminators = {0x80028: ".", 0x82028: "?", 0x8302d: "!", 0x41014: ",", 0x4001e: ":", 0x4101e: ";"}
            while pointer.value:
                terminator = ctypes.c_int()
                value = dll.espeak_TextToPhonemesWithTerminator(ctypes.byref(pointer), 1, 2, ctypes.byref(terminator))
                if value:
                    punctuation = terminators.get(terminator.value & 0xfffff, "")
                    phonemes = re.sub(r"\([^)]+\)", "", value.decode("utf-8")) + punctuation
                    # Direct Piper opts in for the confirmed eSpeak ellipsis
                    # clause. Defer the separator until another nonempty clause
                    # arrives: no trailing/duplicate space or punctuation edit.
                    if (pending_word_break and sentence and phonemes
                            and not sentence[-1].isspace() and not phonemes[0].isspace()):
                        sentence.append(" ")
                    if punctuation in (",", ":", ";"):
                        phonemes += " "
                    sentence.extend(unicodedata.normalize("NFD", phonemes))
                    pending_word_break = (separate_ellipsis_clauses
                        and (terminator.value & 0xfffff) == 0x4901e
                        and not (terminator.value & 0x80000))
                if terminator.value & 0x80000:
                    result.append(_merge_clusters(sentence, vowel_clusters))
                    sentence = []
                    pending_word_break = False
            if sentence:
                result.append(_merge_clusters(sentence, vowel_clusters))
            return result


def _merge_clusters(phones, clusters):
    """Piper's longest-match vowel-cluster contract, before ID lookup."""
    clusters = {tuple(c) for c in clusters or ()}
    if not clusters:
        return phones
    maximum = max(map(len, clusters))
    result = []
    index = 0
    while index < len(phones):
        size = next((n for n in range(min(maximum, len(phones)-index), 1, -1)
                     if tuple(phones[index:index+n]) in clusters), 1)
        result.append("".join(phones[index:index+size]))
        index += size
    return result
