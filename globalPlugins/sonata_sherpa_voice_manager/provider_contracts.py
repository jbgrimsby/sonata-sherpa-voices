"""Load owned installer metadata without loading the synth or exposing its libs."""
import hashlib
import importlib.util
from pathlib import Path
import sys
import threading

_CONTRACTS=frozenset(('sonata_mesm_tts','sonata_lightweight_tts','sonata_kitsune',
    'sonata_kitten2','sonata_language_backends1211','sonata_linnet','sonata_compact_tts',
    'sonata_persian_public','sonata_kokoro_japanese'))
_LOCK=threading.RLock()


def load(name):
    """Use only a fixed bundled metadata file, not ambient import search paths."""
    if name not in _CONTRACTS:
        raise ValueError('Unknown Sonata installer contract')
    path=Path(__file__).resolve().parents[2]/'libs'/(name+'.py')
    identity=hashlib.sha256(str(path).encode('utf8')).hexdigest()[:16]
    key='_sonata_manager_contract_'+name+'_'+identity
    with _LOCK:
        existing=sys.modules.get(key)
        if existing is not None:
            if Path(existing.__file__).resolve()!=path:
                raise ImportError('Sonata installer contract location changed')
            return existing
        spec=importlib.util.spec_from_file_location(key,path)
        if spec is None or spec.loader is None:
            raise ImportError('Could not load bundled Sonata installer contract: '+name)
        module=importlib.util.module_from_spec(spec)
        sys.modules[key]=module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(key,None)
            raise
        return module
