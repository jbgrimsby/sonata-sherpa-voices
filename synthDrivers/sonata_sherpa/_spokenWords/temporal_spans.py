"""Atomic rejected temporal spans shared by independent normalization bundles."""
OPAQUE_TEMPORAL = '(?P<opaqueTemporal>(?<!\\w)(?:\\d{5,30}[-/.]\\d{1,2}[-/.]\\d{1,2}|\\d{1,2}[-/.]\\d{1,2}[-/.]\\d{5,30}|[+-]\\d{1,6}:\\d{2}(?::\\d{2})?(?:[.,]\\d{1,30})?|(?!(?:\\d{1,3}-)?\\d{3}-\\d{3}-\\d{4}(?![\\w/-]))\\d{1,4}(?:[-/]\\d{1,4}){3,8}|\\d{1,4}[-/]\\d{1,2}[-/]\\d{2,4}\\.\\d{1,30}|\\d{1,6}(?::\\d{1,6}){3,8}(?:[.,]\\d{1,30})?|\\d{1,6}:\\d{2}(?::\\d{2})?[.,]\\d{1,30}(?:[.,:]\\d{1,30}){1,8}|\\d{1,30}[dhms](?:[ ]{0,3}\\d{1,30}[dhms]){0,3}(?::+[ ]{0,3}\\d{1,30}[dhms]?)+(?!:)))(?!\\w)'

# The existing bounded numeric-offset fallback belongs to every basic path,
# including English. It is not clock, zone or range interpretation. Keep the
# exact guard already reviewed in the language-specific helper.
OPAQUE_CLOCK_OFFSET = (r'(?P<opaqueBasicClockOffset>(?<!\d)\d{1,2}:\d{2}(?::\d{2})?'
                       r'[+\-\u2212]\d{1,6}(?::\d{1,6}){0,2}(?![\w:]))')

# Reuse the existing bounded Windows-resource contract. Its group is distinct
# from First-only firstWindowsPath so combined tokenizers remain compilable.
WINDOWS_RESOURCE = '(?P<opaqueWindowsResource>(?<!\\w)(?:"[A-Za-z]:[\\\\/][^"\\r\\n]{1,1024}"|\'[A-Za-z]:[\\\\/][^\'\\r\\n]{1,1024}\'|(?:[A-Za-z]:[\\\\/]|\\\\\\\\[^\\\\/\\s]{1,128}[\\\\/])(?:[^\\\\/\\r\\n<>|"*?:]{1,255}[\\\\/]){0,15}[^\\\\/\\r\\n<>|"*?:]{1,255}\\.[A-Za-z0-9]{1,16}(?!\\w)|(?:[A-Za-z]:[\\\\/]|\\\\\\\\[^\\\\/\\s]{1,128}[\\\\/])[^\\s<>|"*?]{1,1024}))'
