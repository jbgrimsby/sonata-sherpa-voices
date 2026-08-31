# Sonata Sherpa Voices working agreements

These rules supplement `C:\Users\jgrim\.codex\AGENTS.md` and apply specifically to Sonata Sherpa Voices.

## Authoritative project and publication boundary

- This Git working copy is the authoritative Sonata Sherpa Voices source project. Do not develop from the installed add-on, a packaged `.nvda-addon`, a ZIP archive, or a validation/staging copy.
- Local edits, commits, builds, and tests do not authorize any GitHub push, release upload, Add-on Store action, email, issue comment, or other external publication.
- Nothing from experimental model work goes to the public repository until Jim explicitly approves the exact stable version and destination.
- NVDA Add-on Store submission must always be performed personally by Jim. An agent may only prepare a plain-text form-answer document and the official form URL.

## Runtime baseline and scope control

- Before release preparation, record the last commit and exact package Jim tested and accepted as the runtime baseline.
- Classify each later change as runtime code, model/catalog data, localization, documentation/credits, packaging, or release metadata.
- Packaging-only, documentation-only, credits-only, localization-only, and metadata-only work must not modify executable runtime code.
- Changes under `synthDrivers`, `globalPlugins`, `libs`, `speechRuntime`, `installTasks.py`, or behavior-affecting files under `resources` are runtime changes unless inspection proves otherwise.
- A runtime change after Jim's approval invalidates the affected runtime approval. Disclose it and repeat the relevant tests. Never hide a runtime change inside a packaging repair.
- Before publication approval, compare the final commit with the tested runtime baseline and report exactly which categories changed.

## Source and package hygiene

- Keep generated `.nvda-addon` files, ZIP files, logs, caches, model downloads, temporary runtimes, extracted packages, and validation directories out of Git.
- Do not package private logs, credentials, tokens, machine-specific paths, test recordings, unapproved voice banks, or experimental model assets.
- Verify licenses, redistribution permission, notices, and requested attribution for every bundled runtime, library, voice, translation, model-related file, and other third-party work.
- Do not publish contributor contact information without explicit permission. Preserve requested contributor credit exactly.
- Keep `manifest.ini`, package filename, changelog, release notes, documentation, and reported version consistent.

## Required build and static validation

- Release builds require a clean Git checkout. Commit the coherent validated milestone before building.
- Build with `build-release.ps1 -OutputPath <exact package path>` from this repository.
- Validate the exact resulting package with `validate-package.ps1` and the locale/document validator when localization or documentation is included.
- Extract the exact final package into a fresh temporary directory and verify archive integrity, `manifest.ini` at the archive root, required files, dependency imports, no duplicate or unsafe paths, and no unintended artifacts.
- Calculate and report the SHA-256 hash of the exact final package.
- If any package content changes afterward, rebuild, revalidate, calculate a new hash, and obtain fresh publication approval.

## Sonata runtime release gate

Test the exact final package, not merely the source tree or an earlier build. Use isolated NVDA configurations where practical and restore Jim's normal NVDA configuration afterward.

For every public Sonata release, verify at minimum:

1. The add-on installs, upgrades, and removes without corrupting NVDA configuration.
2. With no model installed, the synthesizer does not initialize incorrectly, NVDA retains speech, and the installation guidance appears only as designed.
3. Both the Sonata Sherpa Voice Manager and Sonata Pocket Voice Manager open and their primary keyboard workflows operate.
4. At least one ordinary sherpa-onnx model installs, loads, speaks, cancels, and uninstalls correctly.
5. The external helper starts, reconnects when appropriate, survives synthesizer/profile switching, and does not reload a healthy model unnecessarily.
6. Speech cancellation is followed by successful speech recovery; Say All, rapid navigation, short utterances, and character speech do not permanently stall the driver.
7. Profile switching, Browse Mode/focus mode transitions, synthesizer switching, speaker/variant switching, rate, pitch, and volume controls operate for the affected model families.
8. Representative model paths are exercised, including Piper-style sherpa models, Kokoro, Pocket TTS, and SuperTonic when those paths are present in the release.
9. Installing, renaming, cloning, previewing, and removing Pocket voices behaves correctly when Pocket or its manager changed.
10. Removing an active model or voice does not leave NVDA permanently silent; documented fallback behavior occurs.
11. The minimum supported NVDA version and the current supported NVDA version both start with the exact package. Test changed behavior on both when compatibility code is affected.
12. Relevant NVDA logs contain no unexplained Sonata error, critical exception, watchdog freeze, helper crash loop, or packaging/import failure.

Tests may be narrowed only when the final diff is demonstrably documentation, credits, localization, packaging, or metadata only and contains no runtime change. The final release report must say which tests were run and which were not required.

## Localization and documentation gate

- Clearly distinguish human-reviewed translations from tool-assisted beta translations.
- When catalogs change, compile every changed catalog and verify placeholders, accelerator markers, encoding, and source-string coverage.
- When broad localization infrastructure or many catalogs change, run the isolated NVDA interface-language test across every supported NVDA interface language.
- When manuals change, validate all localized HTML documents for parseability, required structure, right-to-left direction where applicable, literal personal names, and absence of translation-service errors or marker debris.
- Do not claim native-language quality without native review. Document known incomplete manuals or beta limitations honestly.

## Release record, rollback, and post-publication verification

- Preserve a release record containing the final commit, package filename, SHA-256 hash, manifest version, NVDA versions tested, automated checks, Jim's human tests, native-language reviews, and known limitations.
- Retain the previous published package and its commit/hash until the new release is independently confirmed available and usable.
- After an authorized GitHub upload, download the published asset and verify its hash against the approved local package before Jim submits an Add-on Store update.
- Do not delete the current validated package, previous rollback package, release record, or Git history during cleanup.
