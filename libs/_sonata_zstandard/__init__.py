"""Private C-only python-zstandard0.25.0 backend;see the bundled BSD notices.

No environment-controlled CFFI/Rust fallbacks or public zstandard-package shadow.
Loaded only when a selected source needs Zstandard decompression.
"""
from .backend_c import (ZstdCompressor, ZstdDecompressor, ZstdError,
                        get_frame_parameters, CONTENTSIZE_UNKNOWN, CONTENTSIZE_ERROR)
