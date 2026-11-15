"""Bounded original-audio page extraction, without a general Parquet dependency.

Original implementation against Google's Snappy format description. A catalog
recipe pins both compressed page and original audio hashes; no row inference.
"""
import hashlib

LIMIT = 16 * 1024**2


def _snappy(raw, expected, limit, check, *, prefix=False, allow_short=False):
    if (type(expected) is not int or not 0 < expected <= (1024**3 if prefix else LIMIT) or
            type(limit) is not int or not 0 < limit <= min(expected,LIMIT) or len(raw) > LIMIT):
        raise ValueError('Invalid bounded Snappy page')
    position = 0

    class Truncated(Exception):
        pass

    def take(count):
        nonlocal position
        if count < 0 or position + count > len(raw):
            raise Truncated()
        value = raw[position:position+count]
        position += count
        return value

    declared = 0
    try:
        for shift in range(0, 35, 7):
            value = take(1)[0]
            declared |= (value & 127) << shift
            if value < 128:
                break
        else:
            raise ValueError('Invalid Snappy length')
    except Truncated:
        raise ValueError('Truncated Snappy length') from None
    if declared != expected:
        raise ValueError('Snappy decoded size changed')
    output = bytearray()
    try:
        while position < len(raw) and len(output)<limit:
            check()
            tag = take(1)[0]
            kind = tag & 3
            if kind == 0:
                count = tag >> 2
                count = count+1 if count < 60 else int.from_bytes(take(count-59), 'little')+1
                if len(output)+count > expected:
                    raise ValueError('Snappy output exceeds pinned size')
                count=min(count,limit-len(output))
                if allow_short:count=min(count,len(raw)-position)
                output.extend(take(count))
            else:
                if kind == 1:
                    count = 4 + ((tag >> 2) & 7)
                    offset = ((tag & 224) << 3) | take(1)[0]
                else:
                    count = 1 + (tag >> 2)
                    offset = int.from_bytes(take(2 if kind == 2 else 4), 'little')
                if not 0 < offset <= len(output) or len(output)+count > expected:
                    raise ValueError('Invalid Snappy copy')
                count=min(count,limit-len(output))
                start = len(output)-offset
                pattern = bytes(output[start:start+min(offset, count)])
                output.extend((pattern * ((count+len(pattern)-1)//len(pattern)))[:count])
    except Truncated:
        if not allow_short:raise ValueError('Truncated Snappy page') from None
    if len(output) != limit and not allow_short:
        raise ValueError('Truncated Snappy output')
    if not prefix and position!=len(raw):raise ValueError('Trailing Snappy input')
    return bytes(output)


def snappy(raw,expected,check=lambda:None):
    return _snappy(raw,expected,expected,check)


def snappy_prefix(raw,declared,limit,check=lambda:None,*,allow_short=False):
    """Decode a checked bounded prefix, never allocate a huge declared page."""
    return _snappy(raw,declared,limit,check,prefix=True,allow_short=allow_short)


def audio(page, recipe, check=lambda: None):
    if hashlib.sha256(page).hexdigest() != recipe['compressed_sha256']:
        raise ValueError('Original compressed page changed')
    codec, size = recipe['codec'], recipe['decoded_bytes']
    if codec == 'snappy':
        decoded = (snappy_prefix(page,size,recipe['decoded_prefix_bytes'],check)
                   if recipe.get('compressed_prefix') else snappy(page, size, check))
    elif codec=='zstd':
        from sonata_pocket_zstd import decode
        decoded=decode(page,size,recipe.get('decoded_prefix_bytes') if recipe.get('compressed_prefix') else None,check)
    elif codec == 'none' and type(size) is int and 0 < size <= LIMIT and len(page) == size:
        decoded = page
    else:
        raise ValueError('Unsupported original audio page codec/size')
    start, count = recipe['audio_offset'], recipe['audio_bytes']
    if any(type(v) is not int for v in (start, count)) or start < 0 or not 0 < count <= LIMIT or start+count > len(decoded):
        raise ValueError('Invalid original audio page slice')
    check()
    return decoded[start:start+count]
