"""Rule-based number formatting using Unicode CLDR data."""

# Vendored version; distribution metadata is not installed in NVDA.

from .engine import FormatOptions, FormatPurpose, FormatResult, RbnfEngine

__version__ = "2.4.1"


__all__ = [
    "__version__",
    "FormatOptions",
    "FormatPurpose",
    "FormatResult",
    "RbnfEngine",
]
