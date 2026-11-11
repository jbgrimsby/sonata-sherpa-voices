"""Reviewed ordinary-sign candidate; no language-independent minus grammar."""
import re

PREFIXES = {'eu': 'minus ', 'fy': 'min ', 'ast': 'menos ', 'ba': 'минус ', 'cv': 'минус ',
            'gu': 'નકારાત્મક ', 'mr': 'उणे ', 'kaa': 'минус ', 'tt': 'минус ', 'uz': 'minus ', 'tk': 'minus ', 'sah': 'минус '}
# TT/UZ unary sources: sourced-lexical-data/tt-uz-ordinary-negative-facts.json.
# TK direct rule / SAH contextual inference: sourced-lexical-data/tk-sah-ordinary-negative-facts.json.
PROVIDER_REPAIRS = frozenset(('am', 'ce', 'cs', 'pl', 'sk', 'tr'))


def negative_integer(n, code, language, cardinal, converters):
    """Repair only qualified integer paths using their own positive grammar.

TR is a reproduced missing-word-separator repair, not a replacement vocabulary.
The five other retained providers declare a negword but reject signed integers.
BA/CV own CLDR -x rules and Basque rule197 license their explicit prefixes.
"""
    if n >= 0 or code not in (set(PREFIXES) | PROVIDER_REPAIRS):
        return None
    if code in PREFIXES:
        from .bounded_cardinals import LIMITS
        limit = 10**9 if code in ('gu', 'mr') else LIMITS[code]
        if abs(n) >= limit:
            raise ValueError('Negative magnitude outside continuous ordinary range')
        prefix = PREFIXES[code]
    else:
        prefix = converters[code].negword.strip() + ' '
    return prefix + cardinal(abs(n), language)


def unary_context(text, start, end):
    """Conservative scalar/list/assignment position, not a dash/arithmetic guess."""
    left_raw = text[:start]
    left = left_raw.rstrip()
    if left and left[-1] not in '([{=:;,':
        return False
    if (left and left[-1] in ':,' and len(left) > 1
            and left[-2].isdigit() and len(left) == len(left_raw)):
        return False
    right = text[end:].lstrip()
    # Closing delimiters do not hide an immediately following arithmetic op.
    right = right.lstrip(')]}').lstrip()
    return not right or right[0] not in '+-−*/\\×÷^=:_'


def project_unicode_minus(text, options, tokenizer, max_matches=256, *, can_render=None,
                          decimal_comma=False):
    """Private length-preserving view; old semantic token ownership wins.

Only an existing unsigned ordinary-number token directly after U+2212 can
qualify. Never widen NUM or globally replace the source. Both old and projected
tokenizers must own the same complete number field, with no structured suffix.
The decimal-comma exception is opt-in: a caller's can_render must independently
accept that exact scalar. Other callers retain the existing zero/grouping guard.
"""
    if not options.get('numbers') or '−' not in text:
        return text
    edits = []
    for count, match in enumerate(tokenizer.finditer(text)):
        if count >= max_matches:
            break
        start, end = match.span()
        if (match.lastgroup != 'number' or not start or text[start - 1] != '−'
                or match[0].startswith(('+', '-'))):
            continue
        # Preserve each caller's existing signed-zero and ID-like fallback.
        if not any(c in '123456789' for c in match[0]):
            continue
        if (re.match(r'0[0-9]|0[, \u00a0\u202f]', match[0])
                and not (decimal_comma and re.fullmatch(r'0,[0-9]+', match[0]))):
            continue
        sign = start - 1
        if not unary_context(text, sign, end):
            continue
        if end < len(text) and (text[end].isalnum() or text[end] == '_'):
            continue
        # Reject a partial scalar next to an attached dot/number separator.
        if end < len(text) and text[end] in './,%':
            if text[end] != '.' or end + 1 < len(text) and text[end + 1].isalnum():
                continue
        projected = '-' + match[0]
        complete = tokenizer.fullmatch(projected)
        if (complete is not None and complete.lastgroup == 'number'
                and (can_render is None or can_render(projected))):
            edits.append(sign)
    if not edits:
        return text
    pieces = list(text)
    for position in edits:
        pieces[position] = '-'
    return ''.join(pieces)
