"""Atomic rejected temporal spans shared by independent normalization bundles."""
import re


# Complete paired quotes establish a bounded rooted resource, not quoted prose.
# Consume it before numeric tokens so spaces inside a path cannot leak counts.
# Keep original source offsets and deliberate caller-owned digit fallback.
_QUOTED_ROOT = r'(?:[A-Za-z]:[\\/]|\\\\|/|\.{1,2}[\\/]|~[\\/]|[A-Za-z][A-Za-z0-9+.-]*://|www\.)'
QUOTED_ROOTED_RESOURCE = (r'(?P<opaqueQuotedResource>"(?=' + _QUOTED_ROOT +
    r')[^"\r\n]{1,16382}"|\'(?=' + _QUOTED_ROOT + r')[^\'\r\n]{1,16382}\')')


def explicit_composite_tokenizer(base, *, times=False, phones=False):
    """Reject qualified unsupported composites only for an enabled category.

    Independently scoped from First's cae4ab85 atomic-span contract. No new
    rate/power/arithmetic/phone grammar;no default basic-tokenizer change.
    Text entrypoints retain their existing16KiB budget and source offsets.
    """
    parts=[]
    if times:
        component=r'[0-9]{1,30}[dhms]'
        # Match the already-supported compact-duration space repertoire.
        # NBSP/narrow NBSP must not permit a valid prefix to escape the guard.
        gap=r'[ \u00a0\u202f]{0,3}'
        field=component+r'(?:'+gap+component+r'){0,3}'
        parts.extend((r'[+-]'+component+r'(?:'+gap+component+r'){1,3}',
            field+gap+r'[/^+*\u00d7\u2212\u00b1\u00f7\u2215\u2044-]'+gap+
            r'[A-Za-z0-9][A-Za-z0-9./^+*\u00d7\u2212\u00b1\u00b2\u00b3-]{0,63}'))
    if phones:
        phone=(r'(?:\+[0-9]{1,3}(?:[ -][0-9]{2,5}){2,4}|'
               r'(?:\+?[0-9]{1,3}[ -])?(?:\([0-9]{3}\)[ ]?|[0-9]{3}[ -])'
               r'[0-9]{3}[ -][0-9]{4}|[0-9]{3}-[0-9]{4})')
        parts.append(phone+r'[ ]?(?:ext\.?|x)[ ]?[0-9]{7,16384}')
    if not parts:return base
    guard=r'(?P<opaqueExplicitComposite>(?<![\w./\\+-])(?:'+'|'.join(parts)+r'))(?!\w)'
    return re.compile(guard+'|'+base.pattern,base.flags)

OPAQUE_TEMPORAL = '(?P<opaqueTemporal>(?<!\\w)(?:\\d{5,30}[-/.]\\d{1,2}[-/.]\\d{1,2}|\\d{1,2}[-/.]\\d{1,2}[-/.]\\d{5,30}|[+-]\\d{1,6}:\\d{2}(?::\\d{2})?(?:[.,]\\d{1,30})?|(?!(?:\\d{1,3}-)?\\d{3}-\\d{3}-\\d{4}(?![\\w/-]))\\d{1,4}(?:[-/]\\d{1,4}){3,8}|\\d{1,4}[-/]\\d{1,2}[-/]\\d{2,4}\\.\\d{1,30}|\\d{1,6}(?::\\d{1,6}){3,8}(?:[.,]\\d{1,30})?|\\d{1,6}:\\d{2}(?::\\d{2})?[.,]\\d{1,30}(?:[.,:]\\d{1,30}){1,8}|\\d{1,30}[dhms](?:[ ]{0,3}\\d{1,30}[dhms]){0,3}(?::+[ ]{0,3}\\d{1,30}[dhms]?)+(?!:)))(?!\\w)'

# The existing bounded numeric-offset fallback belongs to every basic path,
# including English. It is not clock, zone or range interpretation. Keep the
# exact guard already reviewed in the language-specific helper.
OPAQUE_CLOCK_OFFSET = (r'(?P<opaqueBasicClockOffset>(?<!\d)\d{1,2}:\d{2}(?::\d{2})?'
                       r'[+\-\u2212]\d{1,6}(?::\d{1,6}){0,2}(?![\w:]))')

# Reuse the existing bounded Windows-resource contract. Its group is distinct
# from First-only firstWindowsPath so combined tokenizers remain compilable.
WINDOWS_RESOURCE = '(?P<opaqueWindowsResource>(?<!\\w)(?:"[A-Za-z]:[\\\\/][^"\\r\\n]{1,1024}"|\'[A-Za-z]:[\\\\/][^\'\\r\\n]{1,1024}\'|(?:[A-Za-z]:[\\\\/]|\\\\\\\\[^\\\\/\\s]{1,128}[\\\\/])(?:[^\\\\/\\r\\n<>|"*?:]{1,255}[\\\\/]){0,15}[^\\\\/\\r\\n<>|"*?:]{1,255}\\.[A-Za-z0-9]{1,16}(?!\\w)|(?:[A-Za-z]:[\\\\/]|\\\\\\\\[^\\\\/\\s]{1,128}[\\\\/])[^\\s<>|"*?]{1,1024}))'
