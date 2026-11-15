"""Reference windows for qualified Pocket checkpoints, without inference imports.

Original recordings/banks remain intact. This limits conditioning supplied to a
selected model, not text chunks, playback duration or downloaded source size.
"""
import math


_LIMITS = {
    **{name+'-6l-20261029': 15 for name in
       ('dutch', 'german', 'italian', 'spanish', 'indonesian')},
    **{name+'-6l-20261029': 6 for name in
       ('portuguese', 'czech', 'estonian', 'polish', 'turkish', 'gujarati',
        'greek', 'hindi', 'marathi', 'kannada', 'malayalam', 'tamil', 'basque')},
    'persian-6l-20261029': 5,  # Preserve the existing author-specific safeguard.
    'wolof-6l-20261031': 6,
    'africa-tts-wol': 15,     # Qualified selector only, not all 92 languages.
    'zh-4l-r23-20261030': 6,
}


def seconds(bundle='', metadata=None):
    metadata = metadata or {}
    if metadata.get('architecture') == 'mandarin-4l-r23':
        return 6
    if metadata.get('sonata_text_policy', {}).get('normalization') == 'persian':
        return 5
    return _LIMITS.get(str(bundle), 30)


def frame_limit(duration, frame_rate=12.5):
    rate = float(frame_rate)
    if not math.isfinite(rate) or not 0 < rate <= 100:
        raise ValueError('Invalid Pocket conditioning frame rate')
    return math.ceil(duration * rate)


def trim(embedding, duration, frame_rate=12.5, prefix=0):
    """Slice only the time axis; never modify the original bank in place."""
    if duration >= 30:
        return embedding
    return embedding[:, :frame_limit(duration, frame_rate)+prefix, :]


def cache_contract(duration):
    # Preserve all unchanged English and other default cache identities.
    return '|reference-window-v1:'+str(duration) if duration < 30 else ''
