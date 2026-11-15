// Sonata's baseline-x64 CPU probe, GPL-3.0-or-later (same as Sonata).
// No CRT, AVX startup code or model dependency.
// XGETBV is executed only after CPUID establishes CPU and OS support.
#include <intrin.h>

static bool contains(unsigned value, unsigned mask) { return (value & mask) == mask; }

static const unsigned required1 = (1u<<0)|(1u<<9)|(1u<<12)|(1u<<13)|
    (1u<<19)|(1u<<20)|(1u<<22)|(1u<<23)|(1u<<26)|(1u<<27)|(1u<<28)|(1u<<29);

// Pure evaluator is also exported for exhaustive missing-feature QA. It never
// changes this process's CPU features or forces an optimized model to load.
extern "C" __declspec(dllexport) unsigned sonata_cpu_v3_from_bits(
    unsigned leaf1, unsigned leaf7, unsigned extended, unsigned xcr0) {
    return contains(leaf1, required1) && contains(leaf7, (1u<<3)|(1u<<5)|(1u<<8)) &&
        contains(extended, (1u<<0)|(1u<<5)) && contains(xcr0, 6) ? 3 : 0;
}

extern "C" __declspec(dllexport) unsigned sonata_cpu_profile() {
#ifdef SONATA_CPU_QA_BASELINE
    // Private QA fixture only; shipping builds never define this macro.
    return 0;
#endif
    int regs[4];
    __cpuid(regs, 0);
    if (regs[0] < 7) return 0;
    __cpuidex(regs, 1, 0);
    const unsigned leaf1 = static_cast<unsigned>(regs[2]);
    // v2: SSE3, SSSE3, CMPXCHG16B, SSE4.1/4.2, POPCNT.
    // v3 additions here: FMA, MOVBE, XSAVE, OSXSAVE, AVX, F16C.
    if (!contains(leaf1, required1)) return 0;
    const unsigned xcr0 = static_cast<unsigned>(_xgetbv(0));
    if ((xcr0 & 6) != 6) return 0; // OS must preserve both XMM and YMM state.
    __cpuidex(regs, 7, 0);
    const unsigned leaf7 = static_cast<unsigned>(regs[1]);
    __cpuid(regs, static_cast<int>(0x80000000u));
    if (static_cast<unsigned>(regs[0]) < 0x80000001u) return 0;
    __cpuidex(regs, static_cast<int>(0x80000001u), 0);
    // LAHF/SAHF (v2) and LZCNT (v3).
    return sonata_cpu_v3_from_bits(leaf1, leaf7, static_cast<unsigned>(regs[2]), xcr0);
}
