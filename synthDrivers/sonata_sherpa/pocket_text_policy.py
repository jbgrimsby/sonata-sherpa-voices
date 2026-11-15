"""Checkpoint-local text contracts, after shared NVDA routing/number expansion.

No English defaults change. Persian folding follows the published training
alphabet, but never silently drops unknown letters/numbers. Root processing
owns number expansion; a model policy must not expand it a second time.
"""
import re
import unicodedata

PERSIAN_FOLD = str.maketrans({
    'ي':'ی', 'ى':'ی', 'ۍ':'ی', 'ې':'ی', 'ك':'ک', 'ڪ':'ک', 'ة':'ه', 'ۀ':'ه',
    'أ':'ا', 'إ':'ا', 'ٱ':'ا', 'ٲ':'ا', 'ٳ':'ا', 'ؤ':'و', 'ۂ':'ه', 'ۃ':'ه',
    'ء':'', 'ـ':'', ',':'،', '?':'؟', ';':'؛', '…':'.',
})


def for_bundle(bundle, policy):
    result=dict(policy)
    if bundle=='turkish-6l-20261029':
        result['normalization']='turkish'
    return result


def turkish_sentences(text):
    # Model publisher's neutral comma guard avoids Pocket's automatic ASCII
    # capitalization without inventing an emotion tag. Adapted from frontend.py
    # at witetech/pocket-tts-turkish 88df358df6b57fb6bddaa82ac7d2d856521b7a20
    # (Apache-2.0). Keep acronym spelling/unknown characters; root processing
    # already owns spoken numbers and letters.
    result=[]
    for sentence in re.split(r'(?<=[.!?…])\s+',text.strip()):
        if not sentence:continue
        position=0
        while position<len(sentence) and sentence[position] in '\"\'(«':position+=1
        end=position
        while end<len(sentence) and sentence[end].isalpha():end+=1
        word=sentence[position:end]
        if word and not (len(word)>1 and word.isupper()):
            first={'I':'ı','İ':'i'}.get(word[0],word[0].lower())
            sentence=sentence[:position]+', '+first+sentence[position+1:]
        result.append(sentence)
    return result


def unsupported(message):
    try:
        from text_boundaries import TextBoundaryError
    except ImportError:
        try:
            from .text_boundaries import TextBoundaryError
        except ImportError:
            TextBoundaryError = ValueError  # standalone pure test host
    return TextBoundaryError(message)


def normalize(text, policy):
    text = str(text)
    if policy.get('normalization')=='africa_ipa':
        from sonata_africa import LANGUAGES
        code=policy.get('africa_language')
        if code not in LANGUAGES:
            raise unsupported('Africa TTS language is unavailable')
        if any(ch.isdecimal() for ch in text):
            raise unsupported('Africa TTS requires expanded number words')
        if len(text)>32768:
            raise unsupported('African code-switch chunk is too long')
        from sonata_africa_codeswitch import convert
        # Dictionary English IPA and native spans share the existing verbatim
        # C path/selected bank. No second model or English family is selected.
        return convert(text,code)
    if policy.get('normalization') == 'wolof':
        try:
            from .pocket_wolof_text import prepare
        except ImportError:
            from pocket_wolof_text import prepare
        text = prepare(text)
    for before, after in policy.get('replace_characters', {}).items():
        text = text.replace(before, after)
    if policy.get('normalization') == 'persian':
        text = unicodedata.normalize('NFC', text).translate(PERSIAN_FOLD)
        text = re.sub('[\u064b-\u065f\u0670\u06d6-\u06ed]', '', text)
        text = re.sub('[\u200b\u200d-\u200f\u202a-\u202e\u2066-\u2069\ufeff\u00ad]', '', text)
        text = re.sub(r'[«»“”‘’"\'`()\[\]{}–—−\-‐/\\*_ |×=+]', ' ', text)
        text = re.sub(r'\s+([.،؛؟!:])', r'\1', text)
        text = re.sub(r'([.،؛؟!:])\1+', r'\1', text)
        text = re.sub(r'\s+', ' ', text).strip().lstrip('.،؛؟!: ')
    if policy.get('remove_semicolons'):
        text = text.replace(';', ',')
    return text


def chunks(text, policy, tokenizer=None):
    """Preflight the complete bounded plan before native audio can begin."""
    text = normalize(text, policy)
    if policy.get('normalization')=='turkish':
        return turkish_sentences(text)
    maximum = policy.get('max_prompt_tokens')
    if maximum is None:
        return [text] if text.strip() else []
    if not isinstance(maximum, int) or not 4 <= maximum <= 48 or tokenizer is None:
        raise ValueError('Invalid checkpoint token policy')
    def prepared(piece):
        piece = piece.strip()
        if policy.get('append_piece_stop') and not piece.endswith(('.', '!', '?', '؟', '…')):
            piece += '.'
        return piece
    def count(piece):
        # Include native short-input padding and terminal punctuation in the
        # budget, not merely the original text length.
        piece = prepared(piece)
        padding = '' if policy.get('native_text_options', {}).get('pad_short') is False else '        '
        return len(tokenizer.encode(padding+piece, out_type=int))
    pieces, current = [], ''
    for word in re.findall(r'\S+\s*', text):
        if count(word) > maximum:
            raise unsupported('One word exceeds this Pocket checkpoint token budget')
        if current and count(current+word) > maximum:
            pieces.append(prepared(current))
            current = ''
        current += word
    if current:
        pieces.append(prepared(current))
    return pieces
