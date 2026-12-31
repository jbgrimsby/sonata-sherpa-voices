"""Owned-player COM lifetime across automatic activation/caller threads.

CoIncrementMTAUsage initializes a previously uninitialized caller without
changing an existing apartment. Its cookie may be released on another thread,
unlike CoInitializeEx/CoUninitialize. Keep it until native player destruction.
Microsoft: /windows/win32/api/combaseapi/nf-combaseapi-coincrementmtausage
"""
import ctypes as ct
import sys
import threading

def _api():
    api=ct.WinDLL('ole32')
    api.CoIncrementMTAUsage.argtypes=[ct.POINTER(ct.c_void_p)]
    api.CoIncrementMTAUsage.restype=ct.c_long
    api.CoDecrementMTAUsage.argtypes=[ct.c_void_p]
    api.CoDecrementMTAUsage.restype=ct.c_long
    return api

class MtaLease:
    def __init__(self):
        self._lock=threading.Lock();self._cookie=None;self._api=_api()
        cookie=ct.c_void_p()
        result=self._api.CoIncrementMTAUsage(ct.byref(cookie))
        if result!=0 or not cookie.value:
            raise OSError(result,'Could not acquire owned-player COM lifetime')
        self._cookie=cookie

    def close(self):
        with self._lock:
            cookie,self._cookie=self._cookie,None
        # Microsoft prohibits this API during process shutdown. Normal player
        # teardown releases explicitly;the OS owns final process reclamation.
        if cookie is None or sys.is_finalizing():return
        result=self._api.CoDecrementMTAUsage(cookie)
        if result!=0:raise OSError(result,'Could not release owned-player COM lifetime')
