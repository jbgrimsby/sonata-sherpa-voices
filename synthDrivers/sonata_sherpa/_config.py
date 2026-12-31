# coding: utf-8

# Copyright (c) 2023 Musharraf Omer
# This file is covered by the GNU General Public License.

import config
from io import StringIO
from configobj import ConfigObj

_configSpec = """[voices]
[[__many__]]
variant = string(default=None)
speaker = string(default=None)
speaker_model = string(default=None)
speaker_identity = string(default=None)
profile = string(default=None)
noise_scale = integer(default=50, min=0, max=100)
length_scale = integer(default=50, min=0, max=100)
noise_w = integer(default=50, min=0, max=100)

[lang]
[[__many__]]
voice = string(default=None)
"""


class SonataConfigManager:
    """Config manager for Sonata."""

    def __init__(self):
        self._confspec = ConfigObj(
            StringIO(_configSpec),
            list_values=False,
            encoding="UTF-8",
        )

    def _section(self, create=False):
        speech = config.conf["speech"]
        if not speech.isSet("sonata_sherpa"):
            if not create:
                return None
            speech["sonata_sherpa"] = {}
        section = speech["sonata_sherpa"]
        section.spec.update(self._confspec)
        return section

    def __contains__(self, key):
        section = self._section()
        return section is not None and key in section

    def __getitem__(self, key):
        section = self._section()
        if section is None:
            raise KeyError(key)
        return section[key]

    def __setitem__(self, key, value):
        self._section(create=True)[key] = value

    def setdefault(self, key, value):
        section = self._section(create=True)
        if key not in section:
            section[key] = value
        return section[key]


SonataConfig = SonataConfigManager()
