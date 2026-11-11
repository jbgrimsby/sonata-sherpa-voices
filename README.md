# Sonata Sherpa Voices

Sonata Sherpa Voices is an offline neural speech synthesizer add-on for NVDA 2026.1 and later. It provides an accessible voice manager, a persistent external speech helper, multilingual model support, automatic language switching, Pocket TTS voice cloning, and audio restoration for source recordings.

Speech is produced locally after the selected models have been installed.

## Installation

Download the current `.nvda-addon` file from the [Releases page](https://github.com/jbgrimsby/sonata-sherpa-voices/releases), open it, and follow NVDA's installation prompts.

The complete user guide is available in [English](doc/en/readme.html) and is included in 74 documentation languages in the `doc` directory.

## Source and licensing

The repository contains the installable add-on layout. See [LICENSE.txt](LICENSE.txt) and [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt) for licensing and attribution information.

ItoFS inference code is provided by Lokutor AI under GNU GPL version 3. Ito
model weights are separately licensed under CC BY-NC-SA 4.0 plus additional
upstream terms. Sonata does not bundle those weights; users must accept the
official gated model terms before installing an Ito voice.

This project is dedicated to the late Raquel Vega. You are missed.
