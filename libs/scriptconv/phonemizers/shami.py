"""Shami (Levantine Arabic / English code-switching) phonemizer.

Wraps the vendored :mod:`scriptconv.phonemizers._thirdparty.shami` text front-end so ShamiVITS ONNX
models can be driven directly from text.  The front-end emits:

* a shared-IPA phoneme stream, and
* a *parallel* per-phoneme language-ID stream (AR / EN / NEUTRAL / PAD)

which code-switching consumers (e.g. ShamiVITS adapters) feed to their models.
"""

from typing import Iterator, List, Tuple

from quebra_frases import sentence_tokenize

from scriptconv.phonemizers.enums import Alphabet
from scriptconv.phonemizers.base import BasePhonemizer, PhonemizedChunks
from scriptconv.phonemizers._thirdparty.shami import (
    TextFrontend,
    SYMBOL_TO_ID,
    ID_TO_SYMBOL,
    VOCAB_SIZE,
    get_default_frontend,
)

__all__ = [
    "ShamiPhonemizer",
    "TextFrontend",
    "SYMBOL_TO_ID",
    "ID_TO_SYMBOL",
    "VOCAB_SIZE",
    "get_default_frontend",
]


class ShamiPhonemizer(BasePhonemizer):
    """Phonemizer for Levantine Arabic + English code-switching (ShamiVITS)."""

    def __init__(self, alphabet: Alphabet = Alphabet.IPA,
                 diacritizer_backend: str = "auto"):
        if alphabet != Alphabet.IPA:
            raise ValueError("ShamiPhonemizer only supports IPA")
        super().__init__(alphabet)
        self.frontend = TextFrontend(diacritizer_backend=diacritizer_backend)

    @classmethod
    def get_lang(cls, target_lang: str) -> str:
        return cls.match_lang(target_lang, ["ar", "en"])

    def phonemize_string(self, text: str, lang: str) -> str:
        """Return the raw IPA string for ``text``.

        This is required by :class:`BasePhonemizer` but is not the preferred
        entry-point for code-switching consumers because it discards language IDs.
        """
        utterance = self.frontend.process(text)
        return utterance.ipa

    def phonemize(self, text: str, lang: str) -> PhonemizedChunks:
        """Return sentence-level phoneme lists."""
        return list(self.phonemize_lazy(text, lang))

    def phonemize_lazy(self, text: str, lang: str) -> Iterator[List[str]]:
        """Sentence-level lists of ShamiVITS symbols, one sentence at a time.

        The front-end emits the model's own 88-symbol inventory, 24 of which are
        multi-character (``d\u0361\u0292``, ``t\u0361\u0283``, ``s\u02e4``, the long vowels ``a\u02d0``/``i\u02d0``/``u\u02d0``,
        the diphthongs ``a\u0361\u026a``/``o\u0361\u028a`` \u2026) plus the ``<bos>``/``<eos>`` sentinels.
        :meth:`BasePhonemizer.phonemize_lazy` splits the phoneme *string* per
        character, which would shred ``i\u02d0`` into ``i`` + ``\u02d0`` \u2014 and a bare ``\u02d0`` is
        not in the inventory, so the tokenizer drops it as OOV and the model is
        fed a shorter, wrong sequence. Yield the front-end's own tokens instead.
        """
        for phonemes, _ in self.phonemize_with_language_ids_lazy(text, lang):
            yield phonemes

    def phonemize_with_language_ids(
        self, text: str, lang: str
    ) -> Tuple[PhonemizedChunks, List[List[int]]]:
        """Return sentence-level phoneme lists and matching per-phoneme language IDs.

        The returned language IDs are integers from :class:`scriptconv.phonemizers._thirdparty.shami.Lang`:
        ``PAD=0``, ``AR=1``, ``EN=2``, ``NEUTRAL=3``.
        """
        all_phonemes: PhonemizedChunks = []
        all_lang_ids: List[List[int]] = []
        for phonemes, lang_ids in self.phonemize_with_language_ids_lazy(text, lang):
            all_phonemes.append(phonemes)
            all_lang_ids.append(lang_ids)
        return all_phonemes, all_lang_ids

    def phonemize_with_language_ids_lazy(
        self, text: str, lang: str
    ) -> Iterator[Tuple[List[str], List[int]]]:
        """Lazy, per-sentence variant of :meth:`phonemize_with_language_ids`.

        Yields ``(phonemes, language_ids)`` one sentence at a time, running the
        text front-end only as each sentence is pulled. The phoneme stream and
        the parallel language-ID stream are produced together per sentence, so
        they can never fall out of alignment. ``list`` of the pairs reproduces
        the two lists returned by :meth:`phonemize_with_language_ids` exactly.
        """
        if not text:
            return
        for sentence in sentence_tokenize(text):
            if not sentence.strip():
                continue
            utterance = self.frontend.process(sentence)
            yield utterance.symbols, utterance.language_ids
