# ItoFS notice

ItoFS inference source is from the Lokutor AI Ito project:
https://github.com/lokutor-ai/ito

The inference source is licensed under GNU GPL version 3. Sonata's Windows
adapter is also distributed under GNU GPL version 3. Model weights are not
bundled. They are separately licensed under CC BY-NC-SA 4.0 plus the upstream
additional terms and require acceptance from the official model repository.

Sonata's October 2026 shared-frontend adaptation supplies punctuation-preserving
eSpeak IPA through ito_begin_phonemes. The native DLL retains ItoFS's original
symbol mapping and streaming inference, but no longer imports or owns eSpeak.
The standalone upstream text runner remains available in main.c; the Sonata DLL
build excludes that independently initialized frontend.
