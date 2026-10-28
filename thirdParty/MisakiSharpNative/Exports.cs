using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using MisakiSharp;

internal static class Exports
{
    private static readonly EnglishG2P AmericanEnglish = new(british: false);

    [UnmanagedCallersOnly(EntryPoint = "SonataMisakiPhonemizeUtf8", CallConvs = new[] { typeof(CallConvCdecl) })]
    public static nint Phonemize(nint text)
    {
        try
        {
            string? input = Marshal.PtrToStringUTF8(text);
            if (input is null)
                return 0;
            string phonemes = AmericanEnglish.Phonemize(input).Phonemes;
            return Marshal.StringToCoTaskMemUTF8(phonemes);
        }
        catch
        {
            return 0;
        }
    }

    [UnmanagedCallersOnly(EntryPoint = "SonataMisakiFree", CallConvs = new[] { typeof(CallConvCdecl) })]
    public static void Free(nint value)
    {
        if (value != 0)
            Marshal.FreeCoTaskMem(value);
    }
}
