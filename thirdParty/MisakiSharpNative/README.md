# Sonata MisakiSharp native frontend

This project builds the shared Windows x64 native frontend used by Sonata's
Kokoro 7M and Paradee integration. It wraps `Lyrcaxis/MisakiSharp` commit
`beb91a9f06ebe5e25e595b5a3c990ee616ad75e5` with two C exports and publishes a
.NET 9 NativeAOT shared library.

Place a checkout of MisakiSharp at `thirdParty/MisakiSharp`, or pass its project
with `-p:MisakiProject=<path>`, then run:

```powershell
dotnet publish .\NativeMisaki.csproj -c Release -r win-x64
```

The compatible American export is `SonataMisakiPhonemizeUtf8`; the additional
`SonataMisakiPhonemizeBritishUtf8` export uses a lazily initialized British
dictionary. Both return allocated UTF-8, freed by `SonataMisakiFree`, and return
null on failure. No managed runtime installation is required by users.

The October29 native library has SHA-256
`12a8dcb57bd4e2bcc9b3df5222679fb3a3e8551a58788420f6c823896b5de3c8`.
Existing American phonemes match the prior shipped library exactly in the
recorded regression corpus; British phonemes match the pinned managed-source
control. Developer source includes `tools/build_misaki_native.ps1` for external
staging, pinned-source validation, and a build receipt. Debug paths/symbols are
disabled; inspect the actual DLL and final package before delivery.

MisakiSharp is Apache-2.0. Its license and required notice are retained under
`resources/licenses`.
