"""Sonata-only urllib transport with Windows chain and hostname verification.

No global SSL injection, opener installation, trust-store mutation or insecure
retry. Local-file reads retain their ordinary urllib behavior. Shared by NVDA
download dialogs and the standalone model helper; imports no NVDA/model code.
"""
import importlib.util
from pathlib import Path
import socket
import ssl
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

_local = threading.local()
_vendor_lock = threading.Lock()
_vendor = None


def _windows_verifier():
    global _vendor
    if sys.platform != "win32":
        raise urllib.error.URLError("Sonata's Windows certificate verifier requires Windows")
    with _vendor_lock:
        if _vendor is None:
            path = Path(__file__).with_name("_sonata_truststore") / "__init__.py"
            name = "_sonata_truststore"
            existing = sys.modules.get(name)
            if existing is not None and Path(existing.__file__).resolve() != path.resolve():
                raise urllib.error.URLError("A different Sonata certificate verifier is already loaded; restart required")
            if existing is None:
                spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[str(path.parent)])
                if spec is None or spec.loader is None:
                    raise urllib.error.URLError("Sonata certificate verifier is missing")
                existing = importlib.util.module_from_spec(spec)
                sys.modules[name] = existing
                try:
                    spec.loader.exec_module(existing)
                except Exception:
                    sys.modules.pop(name, None)
                    raise
            if existing.__version__ != "0.10.5":
                raise urllib.error.URLError("Unexpected Sonata certificate verifier version")
            _vendor = existing
    return _vendor


def _new_context():
    try:
        context = _windows_verifier().SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.verify_mode = ssl.CERT_REQUIRED
        context.check_hostname = True
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        # Match urllib's usual HTTP/1.1 transport; do not negotiate unsupported h2.
        context.set_alpn_protocols(["http/1.1"])
        return context
    except urllib.error.URLError:
        raise
    except Exception as error:
        raise urllib.error.URLError("Sonata could not initialize secure Windows certificate verification") from error


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, newurl):
        if (urllib.parse.urlsplit(request.full_url).scheme.lower() == "https"
                and urllib.parse.urlsplit(newurl).scheme.lower() != "https"):
            if response is not None:
                response.close()
            raise urllib.error.HTTPError(request.full_url, code,
                                         "Sonata refused an HTTPS-to-insecure redirect", headers, None)
        return super().redirect_request(request, response, code, message, headers, newurl)


def _opener():
    opener = getattr(_local, "opener", None)
    if opener is None:
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=_new_context()), _SafeRedirect())
        _local.opener = opener
    return opener


def urlopen(url, data=None, timeout=socket._GLOBAL_DEFAULT_TIMEOUT):
    """Open one Sonata request; certificate failures never trigger weaker retries."""
    address = url.full_url if isinstance(url, urllib.request.Request) else url
    if urllib.parse.urlsplit(address).scheme.lower() not in ("http", "https"):
        return urllib.request.urlopen(url, data=data, timeout=timeout)
    return _opener().open(url, data=data, timeout=timeout)
