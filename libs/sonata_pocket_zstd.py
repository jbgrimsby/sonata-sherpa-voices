"""Bounded,cancellable decoding of pinned original Zstandard audio pages."""
import io

LIMIT=16*1024**2
WINDOW=8*1024**2


def decode(raw,expected,limit=None,check=lambda:None,*,allow_short=False):
    from _sonata_zstandard import ZstdError
    try:return _decode(raw,expected,limit,check,allow_short=allow_short)
    except ZstdError as error:raise ValueError('Invalid Zstandard source page: '+str(error)) from error


def _decode(raw,expected,limit=None,check=lambda:None,*,allow_short=False):
    if limit is None:limit=expected
    if (type(expected) is not int or not 0<expected<=1024**3 or
            type(limit) is not int or not 0<limit<=min(expected,LIMIT) or
            not isinstance(raw,bytes) or not 0<len(raw)<=LIMIT):
        raise ValueError('Invalid bounded Zstandard page')
    check()
    from _sonata_zstandard import ZstdDecompressor,get_frame_parameters,CONTENTSIZE_UNKNOWN
    parameters=get_frame_parameters(raw)
    if parameters.window_size>WINDOW:raise ValueError('Zstandard window exceeds memory bound')
    if parameters.content_size not in (CONTENTSIZE_UNKNOWN,expected):raise ValueError('Zstandard declared extent differs')
    # Pinned0.25.0 C backend passes this BYTE value directly to
    # ZSTD_DCtx_setMaxWindowSize (despite the docs' kibibyte wording).
    # A separate context avoids unsafe sharing between preview workers.
    context=ZstdDecompressor(max_window_size=WINDOW)
    if limit==expected:
        # Known frame sizes were checked above;unknown-size frames get this
        # explicit output allocation cap. The one-shot API verifies completion
        # and rejects concatenated/trailing data. Never allocate declared GiB.
        result=context.decompress(raw,max_output_size=expected,allow_extra_data=False)
        check()
        if len(result)!=expected:raise ValueError('Zstandard decoded extent differs')
        return result
    output=bytearray()
    with context.stream_reader(io.BytesIO(raw),read_size=65536,read_across_frames=False) as stream:
        while len(output)<limit:
            check();block=stream.read(min(65536,limit-len(output)))
            if not block:break
            output.extend(block)
        check()
    if len(output)!=limit and not allow_short:raise ValueError('Truncated Zstandard output')
    return bytes(output)
