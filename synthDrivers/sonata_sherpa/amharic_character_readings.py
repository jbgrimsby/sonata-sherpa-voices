"""Four sourced Amharic explicit-spelling readings,not ordinary G2P rules.

Jim permits these received spelling components inside words (December17).
No assertion of original standalone TextInfo identity or dictionary no-match.
Only fixed internal phones reach the native verbatim consumer after G2P.
"""
import hashlib
from pathlib import Path

IDENTITY = 'africa-tts-big-fast-6l'
REVISION = 'africa-f3b81a61-hybrid-20261107-v1'
BUNDLE_SHA256 = 'fb3cc0902ec6e55228609c881db666c6ff17ee3792ed33ccd17171dd28d642aa'
PHONES = {'ቍ':'k’wɨ', 'ኍ':'hwɨ', 'ኵ':'kwɨ', 'ጕ':'ɡwɨ'}


def selected(metadata, language):
    return (isinstance(metadata, dict) and metadata.get('catalog_id') == IDENTITY
        and metadata.get('model_revision') == REVISION and metadata.get('engine') == 'pocket_native'
        and metadata.get('pocket_family') == 'africa' and metadata.get('africa_language') == 'amh'
        and metadata.get('pocket_bundle') == 'africa-tts-amh' and language == 'am')


def request(text, metadata, language, *, character_mode=False, protected=False):
    return (character_mode is True and not protected and type(text) is str
            and text in PHONES and selected(metadata, language))


def repair(packet, text, language, metadata):
    # The received scalar can be a component of a word under the approved scope.
    # Existing names,substitutions and silence always win over this unresolved gap.
    if type(text) is str and selected(metadata, language):
        return [(raw, raw, 'bundled_amharic_model_reading')
                if words is None and type(raw) is str and raw in PHONES
                else (raw, words, kind) for raw, words, kind in packet]
    return packet


def helper_selected(engine):
    policy = getattr(engine, 'text_policy', {})
    if (policy.get('normalization') != 'africa_ipa' or policy.get('africa_language') != 'amh'
            or 'amh' not in getattr(engine, '_africa_languages', ())):
        return False
    path = Path(engine.bundle_dir) / 'bundle.json'
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == BUNDLE_SHA256


def after_preparation(text, pieces, engine, *, character_mode=False):
    if character_mode is True and type(text) is str and text in PHONES and helper_selected(engine):
        if pieces != [text]:
            raise ValueError('Amharic spelling frontend changed before its fixed reading')
        return [PHONES[text]]
    return pieces
