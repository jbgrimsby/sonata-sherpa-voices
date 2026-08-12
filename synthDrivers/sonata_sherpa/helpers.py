# coding: utf-8

# Copyright (c) 2021 Blind Pandas Team
# This file is covered by the GNU General Public License.

import os


import wx
from gui.settingsDialogs import NVDASettingsDialog, SpeechSettingsPanel


PLUGIN_DIRECTORY = os.path.abspath(os.path.dirname(__file__))
LIB_DIRECTORY = os.path.join(PLUGIN_DIRECTORY, "lib")
def update_displaied_params_on_voice_change(synth):
    """Refresh every instantiated speech panel, including a hidden category."""
    settings_dialogs = [
        window
        for window in wx.GetTopLevelWindows()
        if isinstance(window, NVDASettingsDialog)
    ]
    if not settings_dialogs:
        return

    def descendants(window):
        for child in window.GetChildren():
            yield child
            yield from descendants(child)

    speakers = list(synth.availableSpeakers.values())
    variants = list(synth.availableVariants.values())
    panels = []
    for settings_dialog in settings_dialogs:
        current = getattr(settings_dialog, "currentCategory", None)
        if isinstance(current, SpeechSettingsPanel):
            panels.append(current)
        panels.extend(
            child
            for child in descendants(settings_dialog)
            if isinstance(child, SpeechSettingsPanel)
        )
    for panel in dict.fromkeys(panels):
        voice_panel = panel.voicePanel
        voice_panel._speakers = speakers
        voice_panel._variants = variants
        voice_panel.speakerList.SetItems([speaker.displayName for speaker in speakers])
        voice_panel.variantList.SetItems([variant.displayName for variant in variants])
        voice_panel.updateDriverSettings("speaker")
        voice_panel.updateDriverSettings("variant")
