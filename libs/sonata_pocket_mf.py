"""Bounded local M4A/AAC reference decoding with Windows Media Foundation.

Original implementation using the documented Source Reader COM ABI. No Torch,
external codec executable, network URL, system setting or new bundled binary.
The caller receives a new PCM WAV; the original recording is never modified.
"""
import ctypes as C
from pathlib import Path
import uuid
import wave

GUID=C.c_ubyte*16
DWORD=C.c_uint32
PTR=C.c_void_p
HRESULT=C.c_int32


def guid(value):return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


def checked(code):
    if code<0:raise RuntimeError('Windows audio decoding failed (0x%08X). Media Foundation/AAC support may be unavailable.'%(code&0xffffffff))


def call(pointer,index,types,*args):
    table=C.cast(pointer,C.POINTER(C.POINTER(PTR))).contents
    result=C.WINFUNCTYPE(HRESULT,PTR,*types)(table[index])(pointer,*args)
    checked(result)


def release(pointer):
    if pointer:
        table=C.cast(pointer,C.POINTER(C.POINTER(PTR))).contents
        C.WINFUNCTYPE(C.c_uint32,PTR)(table[2])(pointer)


def decode(source,target,seconds=30,cancel_check=None,maximum_source_bytes=16*1024**2):
    source=Path(source).resolve();target=Path(target)
    if source==target.resolve():raise ValueError('Decoded reference must not replace its original')
    # None is explicit local-file mode, not a relaxed network download policy.
    # ReadSample still stops at the decoded duration/format/sample-count bounds.
    if maximum_source_bytes is not None and (type(maximum_source_bytes) is not int or not 1<=maximum_source_bytes<=4*1024**3):
        raise ValueError('Invalid local media source-size budget')
    if (not source.is_file() or source.stat().st_size<1 or
            (maximum_source_bytes is not None and source.stat().st_size>maximum_source_bytes)):
        raise ValueError('Invalid bounded local audio source')
    # Local preparation may inspect30s of leading silence plus30s of reference.
    maximum_seconds=60 if maximum_source_bytes is None else 30
    if not isinstance(seconds,(int,float)) or isinstance(seconds,bool) or not 0<seconds<=maximum_seconds:
        raise ValueError('Invalid reference decoding duration')
    def check():
        if cancel_check and cancel_check():raise InterruptedError('Pocket audio preparation cancelled')
    check()
    ole=C.WinDLL('ole32.dll');mf=C.WinDLL('mfplat.dll');reader_dll=C.WinDLL('mfreadwrite.dll')
    ole.CoInitializeEx.argtypes=[PTR,DWORD];ole.CoInitializeEx.restype=HRESULT
    ole.CoUninitialize.argtypes=[];ole.CoUninitialize.restype=None
    mf.MFStartup.argtypes=[DWORD,DWORD];mf.MFStartup.restype=HRESULT
    mf.MFShutdown.argtypes=[];mf.MFShutdown.restype=HRESULT
    mf.MFCreateMediaType.argtypes=[C.POINTER(PTR)];mf.MFCreateMediaType.restype=HRESULT
    reader_dll.MFCreateSourceReaderFromURL.argtypes=[C.c_wchar_p,PTR,C.POINTER(PTR)]
    reader_dll.MFCreateSourceReaderFromURL.restype=HRESULT
    initialized=started=False
    reader=PTR();media=PTR();actual=PTR()
    try:
        checked(ole.CoInitializeEx(None,0));initialized=True
        checked(mf.MFStartup(0x00020070,0));started=True
        check();checked(reader_dll.MFCreateSourceReaderFromURL(str(source),None,C.byref(reader)))
        checked(mf.MFCreateMediaType(C.byref(media)))
        major=guid('48eba18e-f8c9-4687-bf11-0a74c9f96a8f');subtype=guid('f7e34c9a-42e8-4714-b74b-cb29d72c35e5')
        audio=guid('73647561-0000-0010-8000-00aa00389b71');pcm=guid('00000001-0000-0010-8000-00aa00389b71')
        bits_key=guid('f2deb57f-40fa-4764-aa33-ed4f2d1ff669')
        for key,value in ((major,audio),(subtype,pcm)):
            call(media,24,[C.POINTER(GUID),C.POINTER(GUID)],C.byref(key),C.byref(value))
        call(media,21,[C.POINTER(GUID),DWORD],C.byref(bits_key),16)
        first=0xfffffffd
        call(reader,4,[DWORD,C.c_int32],0xfffffffe,False)
        call(reader,4,[DWORD,C.c_int32],first,True)
        call(reader,7,[DWORD,PTR,PTR],first,None,media)
        call(reader,6,[DWORD,C.POINTER(PTR)],first,C.byref(actual))
        values=[]
        for key in ('5faeeae7-0290-4c31-9e8a-c534f68d9dba','37e48bf5-645e-4c5b-89de-ada9e29b696a','f2deb57f-40fa-4764-aa33-ed4f2d1ff669'):
            key=guid(key);value=DWORD()
            call(actual,7,[C.POINTER(GUID),C.POINTER(DWORD)],C.byref(key),C.byref(value));values.append(value.value)
        rate,channels,bits=values
        if not 8000<=rate<=96000 or channels not in (1,2) or bits!=16:raise ValueError('Unsupported decoded reference format')
        budget=int(rate*seconds)*channels*2;written=0
        with wave.open(str(target),'wb') as output:
            output.setnchannels(channels);output.setsampwidth(2);output.setframerate(rate)
            for _ in range(100000):
                check();sample=PTR();flags=DWORD();timestamp=C.c_int64()
                try:
                    call(reader,9,[DWORD,DWORD,PTR,C.POINTER(DWORD),C.POINTER(C.c_int64),C.POINTER(PTR)],
                         first,0,None,C.byref(flags),C.byref(timestamp),C.byref(sample))
                    if flags.value&1:raise RuntimeError('Windows audio reader reported a decode error')
                    if flags.value&0x20:raise ValueError('Audio format changed during reference decoding')
                    if sample:
                        buffer=PTR();address=PTR();capacity=DWORD();length=DWORD();locked=False
                        try:
                            call(sample,41,[C.POINTER(PTR)],C.byref(buffer))
                            call(buffer,3,[C.POINTER(PTR),C.POINTER(DWORD),C.POINTER(DWORD)],C.byref(address),C.byref(capacity),C.byref(length));locked=True
                            if not address or length.value>16*1024**2 or length.value>capacity.value:
                                raise ValueError('Decoded audio buffer exceeds reference budget')
                            take=min(length.value,budget-written);take-=take%(channels*2)
                            output.writeframesraw(C.string_at(address,take));written+=take
                        finally:
                            try:
                                if locked:call(buffer,4,[])
                            finally:release(buffer)
                    if flags.value&2 or written>=budget:break
                finally:release(sample)
            else:raise ValueError('Audio decoder exceeded bounded sample count')
        check()
        if not written:raise ValueError('No audio decoded from source recording')
        return target
    except Exception:
        target.unlink(missing_ok=True);raise
    finally:
        release(actual);release(media);release(reader)
        if started:mf.MFShutdown()
        if initialized:ole.CoUninitialize()
