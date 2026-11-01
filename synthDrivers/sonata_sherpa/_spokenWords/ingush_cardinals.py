"""Bounded modern Ingush counting lesson: positive 1..39.

The modern lesson explicitly gives all 1..20 and twenty-plus composition.
Do not substitute older 1963 spellings, particularly seventeen/eighteen.
Forty-plus linking variants remain unverified. Independent digits unchanged.
"""
LIMIT = 40
_LOW = ('цаӏ шиъ кхоъ диъ пхиъ ялх ворхӏ бархӏ ийс итт '
        'цхьайтта шийтта кхойтта дийтта пхийтта ялхайтта вурийтта барайтта ткъеста ткъо').split()


def cardinal(n):
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside verified positive Ingush cardinal range')
    return _LOW[n - 1] if n <= 20 else 'ткъаь ' + _LOW[n - 21]
