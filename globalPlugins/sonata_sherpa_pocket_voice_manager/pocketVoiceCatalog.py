# coding: utf-8
"""Downloadable Pocket TTS reference voices from Kyutai's Hugging Face repository."""
import json
import urllib.parse
import urllib.request
from pathlib import Path

# Load the one pure download module without importing a synthesizer or UI package.
import importlib.util as _https_importlib
import sys as _https_sys
_https_path = Path(__file__).resolve().parents[2] / "libs/sonata_https.py"
network = _https_sys.modules.get("_sonata_https")
if network is None:
    _https_spec = _https_importlib.spec_from_file_location("_sonata_https", _https_path)
    network = _https_importlib.module_from_spec(_https_spec)
    _https_sys.modules[_https_spec.name] = network
    _https_spec.loader.exec_module(network)
elif Path(network.__file__).resolve() != _https_path.resolve():
    raise ImportError("A different Sonata download module is loaded; restart required")

_language_path = _https_path.with_name('sonata_pocket_languages.py')
languages = _https_sys.modules.get('_sonata_pocket_languages')
if languages is None:
    _language_spec = _https_importlib.spec_from_file_location('_sonata_pocket_languages', _language_path)
    languages = _https_importlib.module_from_spec(_language_spec)
    _https_sys.modules[_language_spec.name] = languages
    _language_spec.loader.exec_module(languages)
elif Path(languages.__file__).resolve() != _language_path.resolve():
    raise ImportError('A different Sonata language module is loaded; restart required')

sources = languages.source_catalog()

_parameter_path = _https_path.with_name('sonata_pocket_parameters.py')
parameters = _https_sys.modules.get('sonata_pocket_parameters')
if parameters is None:
    _parameter_spec = _https_importlib.spec_from_file_location('sonata_pocket_parameters', _parameter_path)
    parameters = _https_importlib.module_from_spec(_parameter_spec)
    _https_sys.modules[_parameter_spec.name] = parameters
    _parameter_spec.loader.exec_module(parameters)
elif Path(parameters.__file__).resolve() != _parameter_path.resolve():
    raise ImportError('A different Sonata parameter module is loaded;restart required')


def load_english_voices():
    """Compatibility entry point, now using the reviewed offline inventory."""
    return [r for r in sources.recordings(languages) if r['reference_language'] == 'en']


def load_voices(bundle, include_other=False):
    rows = sources.for_target(dict(bundle=bundle, language=languages.bundle_language(bundle)), languages)
    if include_other:
        rows.extend(r for r in sources.recordings(languages) if r['reference_language'] != languages.bundle_language(bundle))
    return rows


def load_installed_catalog(targets):
    return sources.catalog(targets, languages, include_indexes=True)
