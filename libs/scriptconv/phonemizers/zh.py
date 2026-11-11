import abc
import unicodedata
from typing import List


from scriptconv.phonemizers.base import BasePhonemizer, _check_alphabet
from scriptconv.phonemizers._thirdparty.zh_num import num2str
from scriptconv.phonemizers.enums import Alphabet


class JiebaPhonemizer(BasePhonemizer):
    """
    A non-phonemizing class that simply uses Jieba to segment Chinese text
    into words with spaces for token separation.
    """
    def __init__(self):
        super().__init__(Alphabet.HANZI)

    @classmethod
    def get_lang(cls, target_lang: str) -> str:
        """
        Validates and returns the closest supported language code.

        Args:
            target_lang (str): The language code to validate.

        Returns:
            str: The validated language code.

        Raises:
            ValueError: If the language code is unsupported.
        """
        # this check is here only to throw an exception if invalid language is provided
        return cls.match_lang(target_lang, ["zh"])

    def phonemize_string(self, text: str, lang: str = "zh") -> str:
        """
        Segments the input Chinese text using Jieba.

        Args:
            text (str): The input sentence.
            lang (str): Language code (must be "zh").

        Returns:
            str: Tokenized text with words separated by spaces.
        """
        try:
            import jieba
        except ImportError as e:
            raise ImportError(
                "jieba is required for the Jieba phonemizer. "
                "Install it with 'pip install jieba' "
                "(or 'pip install scriptconv[zh-phonemizers]')."
            ) from e
        lang = self.get_lang(lang)
        seg_list = jieba.cut(text, cut_all=False)
        # NFKC folds full-width digits (e.g. "３") to ASCII so num2str's
        # DIGITS table (keyed by ASCII "0"-"9") never raises KeyError on them
        seg_list = [num2str(unicodedata.normalize("NFKC", w)) if w.isdigit() else w for w in seg_list]
        return " ".join(seg_list)


class BaseChinesePinyinPhonemizer(BasePhonemizer):
    """
    Base class for Chinese phonemizers using different pinyin G2P libraries.
    Supports optional IPA conversion and segmentation via Jieba.
    """

    def __init__(self, alphabet=Alphabet.PINYIN, jieba: bool = True, retone=True):
        """
        Initializes the phonemizer.

        Args:
            ipa (bool): Whether to convert pinyin to IPA.
            jieba (bool): Whether to segment text using Jieba before phonemization.
        """
        _check_alphabet(self, alphabet, [Alphabet.PINYIN, Alphabet.IPA])
        super().__init__(alphabet)
        self.jieba = jieba
        self.retone = retone
        try:
            from pinyin_to_ipa import pinyin_to_ipa
        except ImportError:
            raise ImportError(
                "pinyin->IPA conversion needs pinyin_to_ipa — install with "
                "`pip install scriptconv[zh-phonemizers]`"
            ) from None
        self.pinyin_to_ipa = pinyin_to_ipa

    @classmethod
    def get_lang(cls, target_lang: str) -> str:
        """
        Validates and returns the closest supported language code.

        Args:
            target_lang (str): The language code to validate.

        Returns:
            str: The validated language code.

        Raises:
            ValueError: If the language code is unsupported.
        """
        # this check is here only to throw an exception if invalid language is provided
        return cls.match_lang(target_lang, ["zh"])

    @staticmethod
    def _retone(p):
        p = p.replace('˧˩˧', '↓')  # third tone
        p = p.replace('˧˥', '↗')  # second tone
        p = p.replace('˥˩', '↘')  # fourth tone
        p = p.replace('˥', '→')  # first tone
        p = p.replace(chr(635) + chr(809), 'ɨ').replace(chr(633) + chr(809), 'ɨ')
        # U+0329 (combining vertical line below, syllabic diacritic) is only
        # ever expected attached to ɻ/ɹ (U+027B/U+0279) above, which the two
        # replacements just consumed; any leftover means pinyin_to_ipa
        # emitted an unanticipated syllabic marking. Rather than crashing in
        # production, leave it in place — it's still valid IPA, just not
        # collapsed to the ɨ shorthand.
        return p

    def to_ipa(self, phones: List[str]) -> List[str]:
        """
        Converts a list of pinyin syllables to IPA. Falls back to the original syllable if conversion fails.

        Args:
            phones (List[str]): List of pinyin syllables or phrases.

        Returns:
            List[str]: Corresponding IPA or original syllables.
        """
        ipa_phones: List[str] = []
        for p in phones:
            if p == " ":
                ipa_phones.append(" ")
                continue
            pho_str = ""
            for sp in p.split():  # G2P might return phrases with multiple syllables
                try:
                    pho = self.pinyin_to_ipa(sp.strip())[0][0]
                    if self.retone:
                        pho = self._retone(pho)
                    pho_str += pho
                except Exception:
                    pass
            ipa_phones.append(pho_str)
        return ipa_phones

    def phonemize_to_list(self, text: str, lang: str) -> List[str]:
        phones: List[str] = []
        lang = self.get_lang(lang)
        if self.jieba:
            import jieba
            for chunk in jieba.cut(text, cut_all=False):
                if chunk.isdigit():
                    # NFKC folds full-width digits (e.g. "３") to ASCII so
                    # num2str's DIGITS table never raises KeyError on them
                    chunk = num2str(unicodedata.normalize("NFKC", chunk))
                phones += self.get_pinyin(chunk)
                phones += [" "]  # keep jieba whitespace
        else:
            phones = self.get_pinyin(text)
        if self.alphabet == Alphabet.IPA:
            phones = self.to_ipa(phones)
        return phones

    def phonemize_string(self, text: str, lang: str = "zh") -> str:
        """
        Converts input text to a space-separated phoneme string.

        Args:
            text (str): The input sentence.
            lang (str): Language code (must be "zh").

        Returns:
            str: Space-separated phoneme string.
        """
        phones: List[str] = self.phonemize_to_list(text, lang)
        return "".join(phones)

    @abc.abstractmethod
    def get_pinyin(self, text: str) -> List[str]:
        """
        Abstract method to be implemented by subclasses for converting text to pinyin.

        Args:
            text (str): Input Chinese text.

        Returns:
            List[str]: List of pinyin tokens.
        """
        return NotImplemented


class G2pCPhonemizer(BaseChinesePinyinPhonemizer):
    """
    Phonemizer using g2pc (CRF-based Grapheme-to-Phoneme converter).
    https://github.com/Kyubyong/g2pC
    """

    def __init__(self, alphabet=Alphabet.PINYIN, jieba: bool = True):
        try:
            from g2pc import G2pC
        except ImportError:
            raise ImportError(
                "g2pc phonemization needs g2pc — install with "
                "`pip install scriptconv[zh-phonemizers]`"
            ) from None
        self.g2p = G2pC()
        super().__init__(alphabet, jieba)

    def get_pinyin(self, text: str) -> List[str]:
        """
        Returns a list of pinyin syllables from g2pc.

        Args:
            text (str): Input Chinese text.

        Returns:
            List[str]: Pinyin tokens.
        """
        return [a[3] for a in self.g2p(text)]


class G2pMPhonemizer(BaseChinesePinyinPhonemizer):
    """
    Phonemizer using g2pM - A Neural Grapheme-to-Phoneme Conversion Package for Mandarin Chinese
    https://github.com/kakaobrain/g2pm
    """

    def __init__(self, alphabet=Alphabet.PINYIN, tone: bool = True, char_split: bool = False, jieba: bool = True):
        try:
            from g2pM import G2pM
        except ImportError:
            raise ImportError(
                "g2pM phonemization needs g2pM — install with "
                "`pip install scriptconv[zh-phonemizers]`"
            ) from None
        self.g2p = G2pM()
        self.tone = tone
        self.char_split = char_split
        super().__init__(alphabet, jieba)

    def get_pinyin(self, text: str) -> List[str]:
        """
        Returns a list of pinyin tokens from g2pM.

        Args:
            text (str): Input Chinese text.

        Returns:
            List[str]: Pinyin tokens.
        """
        return self.g2p(text, tone=self.tone, char_split=self.char_split)


class XpinyinPhonemizer(BaseChinesePinyinPhonemizer):
    """
    Phonemizer using xpinyin (basic pinyin generator with optional tone marks).
    """

    def __init__(self, alphabet=Alphabet.PINYIN, tone_marks: str = "numbers", jieba: bool = True):
        try:
            from xpinyin import Pinyin
        except ImportError:
            raise ImportError(
                "xpinyin phonemization needs xpinyin — install with "
                "`pip install scriptconv[zh-phonemizers]`"
            ) from None
        self.g2p = Pinyin()
        self.tone_marks = tone_marks
        super().__init__(alphabet, jieba)

    def get_pinyin(self, text: str) -> List[str]:
        """
        Returns a list of pinyin tokens from xpinyin.

        Args:
            text (str): Input Chinese text.

        Returns:
            List[str]: Pinyin tokens.
        """
        return self.g2p.get_pinyin(text, tone_marks=self.tone_marks).split("-")


class PypinyinPhonemizer(BaseChinesePinyinPhonemizer):
    """
    Phonemizer using pypinyin (comprehensive and accurate pinyin library).
    """

    def __init__(self, alphabet=Alphabet.PINYIN, jieba: bool = True):
        try:
            from pypinyin import pinyin
        except ImportError:
            raise ImportError(
                "pypinyin phonemization needs pypinyin — install with "
                "`pip install scriptconv[zh]`"
            ) from None
        self.g2p = pinyin
        super().__init__(alphabet, jieba)

    def get_pinyin(self, text: str) -> List[str]:
        """
        Returns a list of pinyin tokens from pypinyin.

        Args:
            text (str): Input Chinese text.

        Returns:
            List[str]: Pinyin tokens.
        """
        return [p[0] for p in self.g2p(text)]
