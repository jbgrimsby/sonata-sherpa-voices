using System;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using MisakiSharp;

internal static class Exports
{
    private static readonly EnglishG2P AmericanEnglish = new(british: false);
    private static readonly Lazy<EnglishG2P> BritishEnglish = new(() => new EnglishG2P(british: true));

    [UnmanagedCallersOnly(EntryPoint = "SonataMisakiPhonemizeUtf8", CallConvs = new[] { typeof(CallConvCdecl) })]
    public static nint Phonemize(nint text)
        => PhonemizeText(text, british: false);

    [UnmanagedCallersOnly(EntryPoint = "SonataMisakiPhonemizeBritishUtf8", CallConvs = new[] { typeof(CallConvCdecl) })]
    public static nint PhonemizeBritish(nint text)
        => PhonemizeText(text, british: true);

    private static nint PhonemizeText(nint text, bool british)
    {
        try
        {
            string? input = Marshal.PtrToStringUTF8(text);
            if (input is null)
                return 0;
            var frontend = british ? BritishEnglish.Value : AmericanEnglish;
            string phonemes = frontend.Phonemize(input).Phonemes;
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
