# Sonata MisakiSharp native frontend

This project builds the shared Windows x64 native frontend used by Sonata's
Kokoro 7M integration. It wraps `Lyrcaxis/MisakiSharp` commit
`beb91a9f06ebe5e25e595b5a3c990ee616ad75e5` with two C exports and publishes a
.NET 9 NativeAOT shared library.

Place a checkout of MisakiSharp at `thirdParty/MisakiSharp`, or adjust the
`ProjectReference` in `NativeMisaki.csproj`, then run:

```powershell
dotnet publish .\NativeMisaki.csproj -c Release -r win-x64
```

The validated library has SHA-256
`301A2BF170803CA4015A580E7DE007275C04B4899439A4EF68D48C205CA74A9A`.

MisakiSharp is Apache-2.0. Its license and required notice are retained under
`resources/licenses`.
