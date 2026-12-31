"""Retain two already-sourced canonical letters on exact AZ spelling route.

This is routing eligibility,not input normalization or a new letter name.
Only actual received graphemes qualify;never join across caller strings or
expand ordinary reading. Existing character_packet owns the reading i.
"""
from .azerbaijani_cis_dot import selected
CANONICAL=frozenset(('İ','I\u0307'))

def spelling_units(metadata,language):
    return CANONICAL if selected(metadata,language)else frozenset()
