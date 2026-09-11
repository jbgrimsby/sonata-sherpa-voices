## Unreleased

## 2026.2
- Add Nabra Arabic Kokoro support with bounded cancellation and shared eSpeak
  data.
- Add tested Catalan, Spanish, Colombian Spanish, Portuguese, and Russian
  model choices, including Phoonnx and Kokoro-based voices.
- Add the licensed OpenVoiceOS Piper catalog and compact sanoTTS PiperLite
  voices while excluding candidates that failed short-utterance testing.
- Filter the Model family list by the selected language while preserving the
  All languages workflow.
- Integrate Fettah Pınar's human-reviewed Turkish translation and complete a
  tool-assisted audit of the remaining beta translations.
- Resolve the Voice Manager Close accelerator conflict and repair shared model
  cleanup and helper-runtime validation.
- Fix fresh AI restoration installation by pinning its verified PyPA bootstrap
  script to an immutable upstream revision.
- Add five exceptionally small English sanoTTS PiperLite voices: Amy Compact,
  Amy Standard, Amy Large, HFC, and Kristin.
- Exclude the experimental Heart and Heart Nano voices after short-utterance
  tests found pronunciation failures.
- Add the Apache-2.0 Catalan Matcha Central grapheme model with 80 speakers.

## 2026.1
- Bundle the Jim Grimsby Jr. Pocket voice and its leveled source recording
  with the speaker's permission as an example of the built-in recording and
  voice-leveling workflow.
- Recommend headset recording and, where supported, Windows 11 automatic
  Voice isolation or Voice Focus; document that effective isolation can make
  AI restoration unnecessary for an otherwise noisy room.
- Add an NVDA-style Add voice menu with microphone recording, existing-file
  cloning, and safe directory rebuilding for Pocket voice banks.
- Allow local microphone samples up to 30 seconds, with restart-from-zero and
  cancellable preview controls before cloning.
- Level active speech toward the recording's loudest speech while preserving
  silence and preventing clipping. Preserve the exact leveled recording beside
  its bank as `voice-name-source.wav`; restarted or abandoned takes remain
  temporary.
- Keep saved source and restored recordings synchronized when their Pocket
  voice is renamed or deleted.
- Rebuild a directory of WAV, FLAC, and OGG sources sequentially without AI
  restoration, replacing matching banks only after validation and reporting
  completed, failed, skipped, or cancelled work.
- Add Alt+V access to the Installed voices list in the Voice Manager.
- Replace the Voice Manager's misleading tab control with NVDA-style
  Installed and Downloadable category navigation, including Control+Tab and
  Control+Shift+Tab switching.
- Use a native Windows list view for installed Pocket voices so large voice
  collections support multi-character type-ahead navigation.
- Warm and reuse one Pocket preview engine only while Manage installed voices
  is open. Stream a longer, chunked preview with an Alt+P Preview/Stop preview
  toggle, then stop playback and release the engine when the dialog closes.
- Make downloadable Piper previews use the same Alt+P Preview/Stop preview
  interaction without interrupting list navigation.
- Keep Alt+P assigned to both preview states by naming the active control
  "Preview stop" in both voice managers.
- Make Piper preview cancellation immediate and stop its audio when the Voice
  Manager closes.
- Announce the newly active Voice Manager category when Control+Tab or
  Control+Shift+Tab changes pages.
- Document three verified AI-restoration examples: Robert Browning's 1888
  recording, a station identification mixed with music and a live baseball
  crowd, and the noisy Apollo 11 Moon-landing transmission. Synchronize the
  examples and final English guidance across all translated user guides.
- Identify PocketTTS as a voice-cloning system in the model lists and details
  instead of presenting its currently installed banks as a fixed speaker count.
- Extend installed Pocket voice previews with the familiar opening from
  Antony's speech in *Julius Caesar*, providing a longer sample of each
  voice's delivery and expression.
- Obtain all 26 standard PocketTTS speaker banks from the shared upstream
  collection during model installation. Bundle only the additional Bria,
  Loona, and Raquel Vega English banks, substantially reducing the add-on
  package size.
- First stable release of Sonata Sherpa Voices.
- Add localized interface catalogs and user guides for NVDA-supported
  languages. Non-English translations are machine-assisted beta translations
  and welcome corrections from native-speaking community members.
- Add GPL 3-or-later release licensing, complete project contact information,
  and upstream credits and license links.

## 0.15.0-test115
- Add Arabic Mixer-TTS with Standard (Mixer 128) and Lightweight (Mixer 80)
  variants, four speakers, a shared Vocos vocoder, and automatic vowelization
  for ordinary Arabic text.

## 0.15.0-test101
- Preserve the manually selected model variant when multiple installed
  variants have the same language match, instead of allowing discovery order
  to select a different variant during every NVDA language command.

## 0.15.0-test100
- Complete support for the documented OptiSpeech family with LightSpeech
  Emily, LightSpeech Mike, and ConvNeXt Emily.
- Group Emily's LightSpeech and ConvNeXt editions as variants while keeping
  Mike as a separate voice family.
- Accept regional eSpeak locale names by falling back to their base language
  when the installed eSpeak build does not expose the regional alias.

## 0.15.0-test99
- Add the OptiSpeech LightSpeech Emily model as an experimental English voice.
- Run OptiSpeech's single ONNX graph in the persistent external helper and
  reuse the shared eSpeak data for its IPA text front end.
- Keep native model generation at 1x and use Sonata's established final
  rate-and-pitch processing for consistent NVDA controls.

## 0.15.0-test98
- Add the MIT-licensed Arabic Emirati Female and Mana Persian community
  Piper voices.
- Install raw Piper ONNX/config pairs transactionally, generate Sherpa token
  tables from their Piper metadata, and bootstrap the shared eSpeak data when
  one of these voices is the first model installed.

## 0.15.0-test90

- Replace the obsolete Standard/Fast Variant grouping with model-family
  variants that describe meaningful installed editions.
- Group Kokoro releases by language, Kitten releases by size and precision,
  Piper voices by quality, Inflect v2 by Nano or Micro, and Melo by English or
  Chinese-English.
- Rebuild the Speaker list and reported NVDA language whenever a Variant is
  selected, while remembering a separate speaker for each installed variant.
- Keep every language profile represented by the installed Kokoro release
  available through the voice manager and show only installed profiles in the
  driver's Variant list.
- Accept old underlying model IDs as a best-effort migration to their new Voice
  family and Variant selection.

## 0.15.0-test89

- Report the language of the currently selected model to NVDA and advertise
  every explicitly supported language from installed voice metadata.
- Stop automatic model changes in response to document language commands.
  Language commands are ignored safely after NVDA has processed characters and
  symbols, so an unavailable language can no longer cancel the utterance.
- Preserve language codes from the Piper catalog instead of installing
  non-English Piper voices as undefined.
- Correct the bilingual Melo Chinese-English profile to use Chinese as its
  primary NVDA language while advertising both Chinese and English support.

## 0.15.0-test88

- Make cloned and downloaded Pocket voices available immediately without
  restarting NVDA, the synthesizer, or Pocket's loaded model.
- Refresh the active helper and NVDA Speaker setting after Pocket voice
  creation, installation, rename, and removal.
- Refresh an already-created Speech settings category even while it is hidden,
  so a renamed speaker is correct when the user returns to that category.
- Preserve the selected speaker when adding or renaming an inactive voice,
  follow an active voice across a rename, and select the first surviving voice
  before deleting the active bank.
- Prevent removal of the final Pocket voice. Keep brief announcements for
  routine operations, while retaining a completion dialog for the longer
  cloning operation.

## 0.15.0-test87

- Store one verified Sherpa `espeak-ng-data` resource outside individual
  voices and point Piper, Inflect, Kitten, Kokoro, and eSpeak-based Matcha
  models to that shared copy.
- Migrate identical data from existing voices only after the shared copy and
  updated voice configurations have been written safely.
- Preserve a model's private data if a future package contains a different
  eSpeak resource, repair a missing or incomplete shared copy from a valid
  model installation, and never remove shared data with an individual voice.

## 0.15.0-test86

- Add the full-precision Inflect Nano v2 and Inflect Micro v2 English models.
- Update the bundled Sherpa native runtime with the post-release VITS changes
  required to load and speak the Inflect models without crashing.
- Add the five-speaker Melo English model with selectable Default, US,
  British, Indian, and Australian voices.
- Keep only full-precision Kokoro 0.19, 1.0, and 1.1 models in the catalog;
  remove the remaining quantized Kokoro entry.

## 0.15.0-test85

- Add TinyTTS English to the Voice Manager after validating CPU inference
  through Sonata's persistent external helper.
- Download only TinyTTS's four ONNX components, pronunciation dictionary, and
  symbol table; avoid its large PyTorch and Transformer dependencies.
- Generate TinyTTS speech in short cancelable requests and return 44.1 kHz PCM
  through the same playback and rate-control path used by the other voices.
- Expand ordinary numbers and spell unknown words or abbreviations so unusual
  screen-reader text remains understandable.

## 0.15.0-test84

- Discover every CPU-compatible Kitten model published in the official
  sherpa-onnx TTS release instead of maintaining a version-by-version list.
- Cache the discovered Kitten catalog and retain the known Kitten models as an
  offline fallback when the release catalog cannot be reached.
- Keep native Pocket support unchanged and separate from Sherpa catalog
  discovery.

## 0.15.0-test83

- Defer the NVDA restart prompt until the Voice Manager is closed.
- Show only one restart prompt after one or more voices are installed or removed.
- Keep install and removal confirmations focused on the completed action, without
  asking for an immediate or manual restart.

## 0.15.0-test81

- Generate speech at native 1-times speed for every Sherpa model.
- Let Sonic provide the complete final speaking-rate adjustment.
- Generate successive small Sherpa chunks continuously so completed audio can
  accumulate in NVDA's playback queue instead of waiting near chunk boundaries.
- Preserve the 25-to-60-character inference limit and latest-request
  cancellation behavior; queued audio is discarded when NVDA cancels speech.
- Add requested trailing silence only at strong sentence punctuation, avoiding
  artificial pauses at mechanical splits and NVDA line/request boundaries.
- Keep Pocket's existing native 1-times streaming and buffering behavior unchanged.
- Retain engine timing diagnostics so all models can be measured consistently at NVDA rate 50.

## 0.15.0-test80

- Make Pocket's streaming buffer calculations aware of Sonic playback speed.
- Prebuffer accelerated Pocket speech adaptively before starting NVDA playback.
- Log Pocket production speed, buffer target, minimum buffer, and low-buffer events.
- Add Sonic-only, 1.5-times hybrid, and 2-times hybrid experimental rate modes.
- Use one streaming Sonic stage for exact final speed and independent pitch.
- Make rate boost extend the shared final speed range for every model family.
- Keep Pocket at native 1-times speed and use Sonic for all Pocket rate changes.
- Log native speed, Sonic correction, first output, processing cost, and audio duration.
- Preserve test79 model lifetime, speakers, cancellation scheduling, and chunking.

## 0.15.0-test79

- Limit every Sherpa inference chunk to 60 characters to reduce cancellation stalls.
- Bound Sherpa lookahead between chunks while retaining overlap to avoid speech gaps.
- Record lookahead wait and cancel-to-stop timing in debug diagnostics.
- Keep the persistent helper, loaded models, Pocket behavior, and latest-request scheduling unchanged.

## 0.15.0-test78

- Start long Sherpa announcements with a 25-to-60-character semantic chunk.
- Use 70-to-100-character follow-up chunks so list-item names and status begin promptly.
- Keep Pocket text handling and all test77 lifecycle, cancellation, speaker, and audio behavior unchanged.

## 0.15.0-test77

- Preserve NVDA text boundaries for the external helper.
- Stream long Sherpa-model announcements in boundary-aware chunks.
- Convert model audio and pitch-adjusted audio in efficient array operations.
- Report helper queue, first-audio, and total synthesis timing at debug level.
- Keep the persistent-helper lifecycle, cancellation, speakers, and model settings unchanged from test76.

## 0.15.0-test76

- Moved Pocket and every Sherpa-backed model into one persistent external
  Sonata speech helper process.
- Kept NVDA responsible for speech sequencing, indexes, WavePlayer playback,
  output-device handling, ducking, and playback cancellation.
- Added request-tagged PCM streaming, soft cancellation, hard cancellation
  for a stuck model, automatic helper restart, and selected-model reload.
- Bundled a separate minimal Python 3.13 helper runtime; the speech helper does
  not depend on or modify the restoration environment.
- Removed silent in-process model fallback. A helper failure can no longer
  cause model inference to resume inside NVDA.
- Reuses the active external model for normal screen-reader utterances instead
  of reloading it on every call to `voice.load()`.
- Binds model-ready state to the current helper process so cached voice
  metadata can never stand in for a model that has not been loaded after a
  crash, restart, or synth switch.
- Fully resets helper lifecycle state when switching away from Sonata and
  reloads the selected voice when switching back.
- Adds cooperative cancellation checks inside Pocket generation so rapid
  navigation normally interrupts the current request without recycling the
  helper process.

## 0.15.0-test70

- Changed PocketTTS temperature default from 0.7 to 0.3 for more deterministic reading.
- Added a Pocket Parameters dialog exposing temperature, LSD steps, and end-of-speech threshold.
- Parameter changes are saved persistently and take effect on the next Pocket utterance without restarting NVDA.
- Added Restore defaults to return to temperature 0.3, LSD steps 1, and EOS threshold -2.0.

## 0.15.0-test69

- Fixed PocketTTS crashing on very long utterances by splitting Pocket-only text at punctuation with a safe whitespace fallback.

## 0.15.0-test68

- Simplified installed voice management actions to Preview, Rename, and Delete.

# 0.15.0-test66

- Pocket Get Voices now shows only verified English collections.
- Excluded the multilingual voice-donations collection until reliable per-file language metadata is available.
- Keeps VCTK, Alba MacKenna, and Voice-Zero English voices.

# 0.15.0-test64

- Replaced `torchaudio.save` with SoundFile/libsndfile for restored WAV output, avoiding the optional TorchCodec dependency.
- Writes a 32-bit float WAV so restoration quality is preserved before PocketTTS creates the voice embedding.
- Preserves the installed Python runtime and downloaded model files; pipeline version 19 refreshes only the patched helper/runtime files.

# 0.15.0-test62

## 0.15.0-test63

- Fixed Resemble Enhance inference with NumPy 2.x by extracting the one-element SciPy `fsolve` result with `.item()` instead of passing the array to `float()`.
- Preserves the installed restoration runtime and downloaded model files; only the runtime source patches are refreshed.
- Bumped restoration pipeline version to 18.

- Forces UTF-8 mode for the embedded restoration helper process.
- Configures helper stdout and stderr as UTF-8 with safe replacement so Unicode symbols in Resemble Enhance tracebacks cannot hide the real inference error on Windows.
- Keeps the existing downloaded runtime and model files; pipeline 17 only refreshes patched helper/runtime files.

# Test61

- Fixed Linux PosixPath tags in the Resemble Enhance hparams YAML on Windows.
- Preserves downloaded runtime and model files.

# Test60

- Replaced the PyPI package's external-command model downloader with the current upstream direct Python downloader.
- Stores Resemble Enhance model files under SonataSherpaVoices\restoration\models.
- Requires no Git, Git LFS, wget, curl, shell, or PATH executable.
- Restoration pipeline version 15 forces the corrected runtime patch.

# 0.15.0-test59

- Decode restoration input through bundled SoundFile/libsndfile instead of torchaudio optional Windows decoders.
- Add explicit missing-command diagnostics around every external restoration process launch.
- Bump restoration pipeline to 14.

## 0.15.0-test56

- Replaced the partial distributed stub with the complete single-process API used by Resemble Enhance.
- Removed the direct TrainLoop import and disabled the training-only visualization hook in enhancer inference.
- Runtime verification now imports the exact production restoration path before installation is marked complete.

0.15.0-test55

- Made the single-process `global_leader_only` replacement compatible with
  both plain and configured decorator forms, including the upstream
  `boardcast_return=True` spelling.
- Replaced `resemble_enhance.utils.__init__` with an inference-only initializer
  so Engine, TrainLoop, control helpers, and other training exports cannot run.
- Bumped the restoration pipeline to 10 so existing runtimes are repatched.

## 0.15.0-test54

- Removed the eager `utils.Engine` training export that imported DeepSpeed whenever any Resemble utility module was loaded.
- Added a post-install diagnostic scan that reports every remaining training-only DeepSpeed reference before the verified inference import check.

## 0.15.0-test53

- Replaced Resemble Enhance's DeepSpeed-dependent distributed helper with a single-process inference implementation.
- The restoration runtime now removes both known DeepSpeed import paths.

## 0.15.0-test52

- Bypasses Resemble Enhance's training-only DeepSpeed import during inference.
- Patches the published denoiser inference module to import `Denoiser` and `HParams` directly.
- Keeps the restoration runtime CPU-only and avoids installing unsupported DeepSpeed on Windows.
- Bumps the restoration pipeline version so Test51 installations repair automatically.

# 0.15.0 test 51

- Replaces any conflicting legacy `rich` package with the official Textualize Rich distribution.
- Verifies both `rich.console` and `rich.panel` before accepting the restoration runtime.
- Bumps the restoration pipeline version so test 50 installations are repaired automatically.

# 0.15.0-test49

- Fixed Resemble Enhance dependency installation by forcing ordinary packages to use PyPI instead of the CPU PyTorch package index.
- Corrected stale ClearVoice wording in the install and error dialogs.

# 0.15.0-test48

- Replaced ClearVoice with Resemble Enhance full denoise-and-enhance restoration pipeline.
- Preserves `<voice>-resemble-enhanced.wav` and encodes PocketTTS from that file.
- Downloads the Resemble model on first restored voice creation.

# 0.15.0-test46

- Log the exact original and restored files used during PocketTTS voice creation, including sizes and SHA-256 hashes.
- Preserve the exact restored WAV beside the voice embedding as `<voice>-restored.wav` for direct listening.
- Log the path passed to `encode_voice()` immediately before encoding.

## 0.15.0-test45

- Accept ClearVoice extensionless RIFF/WAVE output files.

## 0.15.0-test43

- Fixed ClearVoice output failure by passing a non-existent output directory, as required by ClearVoice.
- Retains test42 clean-start trimming with a 75 ms safety margin.

## 0.15.0-test42

- Trim low-level leading noise after ClearVoice restoration while retaining a 75 ms safety margin before detected speech.
- Refresh the external restoration helper automatically after add-on updates, avoiding a reinstall of Python, Torch, ClearVoice, or downloaded models.

## 0.15.0-test41

- Run ClearVoice from its writable LocalAppData runtime so its relative `checkpoints` model folder can be created.
- Keep full restoration tracebacks in the NVDA log, while showing a short accessible error dialog.

## 0.15.0-test40

- Fixed ClearVoice output handling: its writer receives an output directory and the helper now copies the generated WAV to Pocket's temporary source path.
- Added an accessible indeterminate progress dialog with staged installation/restoration status.
- Preserved and reports the helper JSON traceback instead of discarding it as “No helper output.”
- Removed the remaining test38 Voice Manager registration/import diagnostic log.

# 0.15.0-test39

- Added optional ClearerVoice full-band AI restoration before Pocket voice cloning.
- Uses an isolated embedded-Python helper with CPU PyTorch and MossFormer2_SE_48K.
- Added a single accessible restoration checkbox; normal cloning remains unchanged when off.
- Removed test38 Pocket settings-panel registration diagnostics.

# 0.15.0-test38

- Removed the experimental leading ellipsis from Pocket utterances.
- Added full debug logging for Pocket Voice Manager module loading, model-path detection, file validation, and NVDA Settings category registration.

## 0.15.0-test36
- Register the Pocket Voice Manager from the main Sonata global plug-in whenever the installed Pocket model files are present, independent of the active synthesizer.

# 0.15.0-test33

- Pocket Voice Manager now creates, renames, lists, and removes cloned `.npy` banks directly in the installed Pocket model's existing `voices` folder.
- No `voice.json` changes are made; Sonata continues discovering banks by scanning that folder.
- Removed the mistaken separate `sonataSherpaVoices\pocketVoices` location.

## 0.15.0-test32

- Integrated the existing Pocket voice creator into Sonata Sherpa Voices.
- The Sonata Pocket Voice Manager appears in NVDA Settings only when a valid Pocket model is installed.
- New cloned voices are stored in Sonata's own user-data folder and are loaded by the Sonata synthesizer.
- Existing standalone Pocket user banks remain supported for compatibility.

## 0.15.0-test31

- Pocket TTS: corrected the isolated letter A so it is sent as `A.` rather than `Ay.`, preventing it from being pronounced like “I.”

## 0.15.0-test28

- Native Pocket now discovers the `.npy` voice banks actually present instead of relying on a frozen install-time speaker map.
- Existing personal banks created by the standalone Pocket add-on are loaded from the NVDA configuration `pocket_tts\voices` folder after restart.
- Missing or removed banks are no longer left as broken speaker entries.

## 0.15.0-test26

- Fixed Kokoro Chinese profiles crashing during speech generation. Multilingual Kokoro now uses both bundled lexicons without forcing a frontend language, matching Sherpa-ONNX multilingual Kokoro usage and allowing English, Chinese, and mixed text.

# 0.15.0-test25

- Split multi-language Kokoro models into lightweight language profiles in the downloadable catalog.
- Each Kokoro language profile exposes only speakers for that language.
- Language profiles share one installed Kokoro model, so adding another language does not redownload the model.
- Migrates an existing all-speakers Kokoro installation into shared model storage when the first language profile is installed.
- Removing one language profile keeps the shared model until the last profile using it is removed.
- Piper installation and voice behavior are unchanged.

# 0.15.0-test24

- Actually added the downloadable Piper preview controls and playback handler.
- Added speaker selection for multi-speaker Piper models.
- Preview remains unavailable for installed voices and non-Piper families.

## 0.15.0-test23

- Restored downloadable Piper voice previews.
- Added speaker selection for multi-speaker Piper models before installation.
- Preview audio is downloaded from the public Piper samples collection and played asynchronously.
- Installed Voices remains unchanged and has no preview controls.

## 0.15.0-test22

- Fixed Installed voices detection by scanning current and legacy voice locations.
- Grouped language variants such as English (United States) under English.
- Renamed VITS / Piper to Piper in the Voice Manager.
- Fixed filtered model lists so rows are rebuilt, focused, and exposed correctly.

# 0.15.0-test21

- Reworked the Voice Manager into separate Installed voices and Downloadable voices tabs.
- Added Language and Model family filters plus text search for downloadable voices.
- Installed voices are now read directly from each installed voice.json file.
- Installed catalog entries remain visible and are marked Installed with the Install button disabled.

## 0.15.0-test20

- Restored Sonata's original adaptive Sherpa thread policy; the global two-thread experiment did not improve synthesis.
- Retained callback-based queued playback for improved speech onset, especially with Piper.
- Retained PocketTTS generation at `num_steps = 1`.
- Restored Supertonic's internal fallback to `num_steps = 8`, but removed Supertonic from the Voice Manager catalog because its known short-utterance loss makes it unsuitable for release.
- Supported Voice Manager engines for this baseline are Piper, Kokoro, Kitten, Matcha, and PocketTTS.

# 0.15.0-test19

- Set Supertonic generation `num_steps` to 1 for real-time synthesis testing.
- Apply the one-step policy to existing Supertonic voices at runtime and to future Voice Manager installs.
- Preserve the test18 callback playback queue, PocketTTS one-step setting, and global two-thread policy.

# 0.15.0-test18

- Route every Sherpa TTS model through the common generation callback.
- Queue callback audio to NVDA WavePlayer while Sherpa continues generating.
- Preserve test17 PocketTTS one-step generation and the global two-thread policy.
- Allow cancellation to stop Sherpa generation through the callback return value.

# 0.15.0-test17

- Set PocketTTS generation `num_steps` to 1 for real-time synthesis testing.
- Retain the global two-thread Sherpa policy from test16.

# 0.15.0 test 16

- Set sherpa-onnx neural-network computation to two threads for every supported model.
- This is a common screen-reader responsiveness policy, not a PocketTTS-only exception.
- No other synthesis, voice, playback, or model settings changed from test 15.

# 0.15.0 test 15

- Added native PocketTTS INT8 support.
- Added Bria and Loona reference voices from the official model package.
- Added PocketTTS zero-shot reference audio generation through sherpa-onnx.
- Preserved Sonata rate, pitch, volume, cancellation, Say All, and profile behavior.

# Sonata Sherpa Voices 0.14.0 test 14

- Added native Supertonic 3 INT8 support.
- Added Supertonic 3 English to the Voice Manager catalog.
- Uses sherpa advanced generation configuration for language and flow steps.

## 0.15.0-test27
- Replaced the unusable Sherpa PocketTTS package with a native ONNX Pocket backend inside the existing Sonata synth driver.
- Pocket model files are downloaded by Sonata Voice Manager from KevinAHM/pocket-tts-onnx.
- Pocket voices use precomputed .npy voice banks only.
- Uses the proven screen-reader settings from the standalone Pocket add-on: 2 ONNX threads, 1 sampling step, temperature 0.7, EOS -2.0, and 24 kHz streaming.
# 0.15.0-test81

- Restored Supertonic 3 English INT8 to the Voice Manager catalog.
- Restored all 10 Supertonic speakers to the driver speaker selector.
- Keep Supertonic generation at native 1x because its native 2x mode returns
  silent audio for many short screen-reader announcements; Sonic supplies rate.
- Base multi-chunk lookahead on Sonic's accelerated playback duration, removing
  long silent gaps while retaining short chunks and responsive cancellation.
- Use measured per-engine lookahead: Supertonic 1.5 seconds, Kokoro 2.0,
  Kitten 2.25, Piper 1.0, and Matcha 0.35.
- Keep Kitten at native 1x because native 2x further damages articulation.
- Retained the stable external-helper architecture and test80 speech fixes.
## 0.15.0-test95

- Made Enter on the Get Pocket voices list invoke Install voice directly.

## 0.15.0-test94

- Made Install voice the default Enter action in Get Pocket voices.
- Made Preview the default Enter action in Manage installed Pocket voices.

## 0.15.0-test93

- Named the catalog list "Available models" and included its shown/total count
  in the accessible list name.
- Added Alt+A as the Available models shortcut.
- Made Escape close the Voice Manager.
- Made Install or Uninstall the default Enter action according to the selected
  model, including when Enter is pressed directly on either model list.

## 0.15.0-test92

- Restored an explicit Uninstall button to the downloadable-model view and
  renamed the installed-model action from Remove to Uninstall.
- Added keyboard mnemonics for Language, Model family, Search, and Speaker.

## 0.15.0-test91

- Removed superseded speech-preparation and unused helper routines.
- Removed unused imports left behind by earlier architecture changes.
- Removed the obsolete maintainer handoff note.
- Removed bundled dependency development material that is not used at runtime,
  including tests, type stubs, compiler files, cached bytecode, and ONNX Runtime
  model-conversion and training utilities.
## 0.15.0-test107

- Updated native PocketTTS English to the official April 2026 model.
- Added PocketTTS models for French, German, Italian, Portuguese, and Spanish.
- Added bundle-aware Pocket ONNX loading while preserving the cancellation,
  buffering, rate-control, and persistent-helper behavior from test106.
- Installed a matching native speaker state with each non-English Pocket model;
  incompatible legacy English banks are no longer exposed for those languages.
- Kept existing test106 English Pocket installations and voice banks working
  through the legacy engine path.
- Added staged Pocket model installation so an interrupted download does not
  destroy a working installation.
