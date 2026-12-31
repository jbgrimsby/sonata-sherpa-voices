// PocketTTS.cpp — Single-file C++ TTS runtime using ONNX Runtime
// https://github.com/VolgaGerm/PocketTTS.cpp
//
// Build with CMake:
//   cmake -B .build -DCMAKE_BUILD_TYPE=Release
//   cmake --build .build -j$(nproc)

// ── Platform (must come first — winsock2.h before windows.h) ────────────────

#ifdef _WIN32
  #ifndef NOMINMAX
    #define NOMINMAX
  #endif
  #ifndef _CRT_SECURE_NO_WARNINGS
    #define _CRT_SECURE_NO_WARNINGS
  #endif
  #include <winsock2.h>
  #include <ws2tcpip.h>
  #include <direct.h>
  #include <io.h>
  #include <fcntl.h>
  #pragma comment(lib, "ws2_32.lib")
  #define ptt_mkdir(path) _mkdir(path)
  #define ptt_close closesocket
  typedef SOCKET ptt_socket_t;
  typedef int socklen_t;
  static constexpr ptt_socket_t PTT_INVALID_SOCKET = INVALID_SOCKET;
  using ssize_t = ptrdiff_t;
#else
  #include <sys/socket.h>
  #include <netinet/in.h>
  #include <arpa/inet.h>
  #include <unistd.h>
  #define ptt_mkdir(path) mkdir(path, 0755)
  #define ptt_close close
  typedef int ptt_socket_t;
  static constexpr ptt_socket_t PTT_INVALID_SOCKET = -1;
#endif

#include <sys/stat.h>
#include <csignal>

// ── External Libraries ──────────────────────────────────────────────────────

#include <onnxruntime_cxx_api.h>
#include <sentencepiece_processor.h>

#define DR_WAV_IMPLEMENTATION
#include "dr_wav.h"

#define DR_MP3_IMPLEMENTATION
#include "dr_mp3.h"

#define DR_FLAC_IMPLEMENTATION
#include "dr_flac.h"

// ── Standard Library ────────────────────────────────────────────────────────

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <deque>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <limits>
#include <memory>
#include <mutex>
#include <numeric>
#include <sstream>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include "pocket_tts_ascii.hpp"

namespace pocket_tts {

#include "pocket_tts_custom_attention.hpp"

// ════════════════════════════════════════════════════════════════════════════
// Types
// ════════════════════════════════════════════════════════════════════════════

static size_t calc_numel(const std::vector<int64_t>& shape) {
    if (shape.empty()) return 0;
    size_t n = 1;
    for (auto d : shape) n *= (d > 0 ? d : 1);
    return n;
}

struct Tensor {
    std::vector<int64_t> shape;
    std::vector<float> data;
    
    Tensor() = default;
    Tensor(std::vector<int64_t> s) : shape(std::move(s)), data(calc_numel(shape), 0.0f) {}
    Tensor(std::vector<float> d, std::vector<int64_t> s) : shape(std::move(s)), data(std::move(d)) {}
    
    size_t numel() const { return data.size(); }
    float* ptr() { return data.data(); }
    const float* ptr() const { return data.data(); }
    
    Tensor& reshape(std::vector<int64_t> ns) {
        int64_t neg = -1, known = 1;
        for (size_t i = 0; i < ns.size(); ++i) {
            if (ns[i] == -1) neg = i;
            else known *= ns[i];
        }
        if (neg >= 0) ns[neg] = numel() / known;
        shape = std::move(ns);
        return *this;
    }
    
    Tensor squeeze(int64_t dim = -1) const {
        std::vector<int64_t> ns;
        for (size_t i = 0; i < shape.size(); ++i)
            if (shape[i] != 1 || (dim >= 0 && (int64_t)i != dim)) ns.push_back(shape[i]);
        if (ns.empty()) ns.push_back(1);
        return Tensor(data, ns);
    }
    
    static Tensor concat(const std::vector<Tensor>& ts, int64_t dim) {
        if (ts.empty()) throw std::runtime_error("Cannot concat empty list");
        if (dim < 0) dim += ts[0].shape.size();
        
        std::vector<int64_t> os = ts[0].shape;
        int64_t total = 0;
        for (const auto& t : ts) total += t.shape[dim];
        os[dim] = total;
        
        Tensor r(os);
        int64_t outer = 1, inner = 1;
        for (int64_t i = 0; i < dim; ++i) outer *= os[i];
        for (size_t i = dim + 1; i < os.size(); ++i) inner *= os[i];
        
        int64_t off = 0;
        for (const auto& t : ts) {
            int64_t td = t.shape[dim], chunk = td * inner;
            for (int64_t o = 0; o < outer; ++o)
                std::memcpy(r.data.data() + o * total * inner + off * inner,
                           t.data.data() + o * chunk, chunk * sizeof(float));
            off += td;
        }
        return r;
    }
    
};

struct TensorI64 {
    std::vector<int64_t> shape;
    std::vector<int64_t> data;
    TensorI64() = default;
    TensorI64(std::vector<int64_t> s) : shape(std::move(s)), data(calc_numel(shape), 0) {}
    size_t numel() const { return data.size(); }
    int64_t* ptr() { return data.data(); }
    const int64_t* ptr() const { return data.data(); }
};

struct Config {
    std::string models_dir = "models", tokenizer_path = "models/tokenizer.model";
    std::string voices_dir = "voices";
    std::string precision = "int8";
    float temperature = 0.7f;
    float eos_threshold = -4.0f;
    int min_frames_before_eos = 0;  // Explicit checkpoint-local opt-in.
    float noise_clamp = 0.0f;
    int lsd_steps = 1, num_threads = 0, first_chunk_frames = 1, max_chunk_frames = 15;
    int eos_extra_frames = -1;  // -1 = auto-calculate from text length
    bool append_terminal_punctuation = true;
    bool pad_short_text = true;
    int short_text_eos_frames = 5, long_text_eos_frames = 3;
    bool verbose = false;
    // Explicit opt-in for models trained on caller-supplied IPA. Existing text
    // preparation remains the default; never infer this from a language name.
    bool verbatim_text = false;
    bool voice_cache = true;
};

struct AudioData {
    std::vector<float> samples;
    int sample_rate = 24000;
    float duration_sec() const { return float(samples.size()) / sample_rate; }
};

using StreamCallback = std::function<bool(const float*, size_t)>;
using CancelCheck = std::function<bool()>;

static bool accepts_eos(float score, float threshold, int step, int minimum) {
    return step >= minimum && score > threshold;
}

// ════════════════════════════════════════════════════════════════════════════
// Utilities
// ════════════════════════════════════════════════════════════════════════════

// ── RNG (xoshiro256**) ──────────────────────────────────────────────────────

namespace rng {
static uint64_t s[4] = {0x123456789ABCDEF0ULL, 0xFEDCBA9876543210ULL, 0x0123456789ABCDEFULL, 0xFEDCBA9876543210ULL};
static inline uint64_t rotl(uint64_t x, int k) { return (x << k) | (x >> (64 - k)); }

static uint64_t next() {
    uint64_t result = rotl(s[1] * 5, 7) * 9, t = s[1] << 17;
    s[2] ^= s[0]; s[3] ^= s[1]; s[1] ^= s[2]; s[0] ^= s[3];
    s[2] ^= t; s[3] = rotl(s[3], 45);
    return result;
}

void seed(uint64_t v) {
    for (int i = 0; i < 4; ++i) {
        v += 0x9E3779B97F4A7C15ULL;
        uint64_t z = (v ^ (v >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        s[i] = z ^ (z >> 31);
    }
}

static float uniform() { return (next() >> 11) * (1.0f / 9007199254740992.0f); }

float normal(float mean = 0, float stddev = 1) {
    float u1 = uniform(), u2 = uniform();
    while (u1 <= 1e-10f) u1 = uniform();
    return mean + stddev * std::sqrt(-2.0f * std::log(u1)) * std::cos(6.283185307179586f * u2);
}

void fill_normal(float* data, size_t n, float mean = 0, float stddev = 1) {
    for (size_t i = 0; i < n; ++i) data[i] = normal(mean, stddev);
}
} // namespace rng

// ── Audio Resampling (Lanczos) ──────────────────────────────────────────────

static std::vector<float> resample(const std::vector<float>& in, int src, int dst) {
    if (src == dst) return in;
    constexpr int K = 16;
    constexpr float PI = 3.14159265358979323846f;
    double ratio = double(dst) / src;
    std::vector<float> out(size_t(in.size() * ratio));
    
    auto sinc = [&](float x) { return std::abs(x) < 1e-6f ? 1.0f : std::sin(PI * x) / (PI * x); };
    auto lanczos = [&](float x) { return std::abs(x) >= K ? 0.0f : sinc(x) * sinc(x / K); };
    
    for (size_t i = 0; i < out.size(); ++i) {
        double sp = i / ratio;
        int64_t c = int64_t(sp);
        float f = float(sp - c), sample = 0, wsum = 0;
        for (int k = -K + 1; k <= K; ++k) {
            int64_t idx = c + k;
            if (idx >= 0 && idx < int64_t(in.size())) {
                float w = lanczos(k - f);
                sample += in[idx] * w;
                wsum += w;
            }
        }
        out[i] = wsum > 0 ? sample / wsum : 0;
    }
    return out;
}

// ── Sentence Splitting ──────────────────────────────────────────────────────
// Splits on sentence-ending punctuation (. ! ?) followed by whitespace or EOF.
// Preserves punctuation with the sentence. Handles common abbreviations.

static std::vector<std::string> split_sentences(const std::string& text) {
    std::vector<std::string> sentences;
    std::string current;
    
    auto is_abbreviation = [](const std::string& s, size_t dot_pos) -> bool {
        if (dot_pos < 2) return false;
        size_t start = dot_pos;
        while (start > 0 && ascii_is_alpha((unsigned char)s[start - 1])) start--;
        std::string word = s.substr(start, dot_pos - start);
        for (auto& c : word) c = ascii_to_lower((unsigned char)c);
        return word == "mr" || word == "mrs" || word == "ms" || word == "dr" || 
               word == "st" || word == "jr" || word == "sr" || word == "vs" ||
               word == "etc" || word == "inc" || word == "ltd" || word == "prof" ||
               word == "gen" || word == "gov" || word == "sgt" || word == "cpl" ||
               word == "pvt" || word == "capt" || word == "lt" || word == "col";
    };
    
    for (size_t i = 0; i < text.size(); ++i) {
        current += text[i];
        
        if ((text[i] == '.' || text[i] == '!' || text[i] == '?')) {
            if (text[i] == '.' && i + 1 < text.size() && text[i + 1] == '.') continue;
            if (text[i] == '.' && i > 0 && text[i - 1] == '.') continue;
            if (text[i] == '.' && is_abbreviation(text, i)) continue;
            if (i + 1 >= text.size() || text[i + 1] == ' ' || text[i + 1] == '"' || text[i + 1] == '\'') {
                size_t start = current.find_first_not_of(" \t\n\r");
                if (start != std::string::npos) {
                    sentences.push_back(current.substr(start));
                }
                current.clear();
            }
        }
    }
    
    if (!current.empty()) {
        size_t start = current.find_first_not_of(" \t\n\r");
        if (start != std::string::npos) {
            sentences.push_back(current.substr(start));
        }
    }
    
    return sentences;
}

// ── Text preparation (matches Python's prepare_text_prompt) ────────────────

static int count_words(const std::string& text) {
    int count = 0;
    bool in_word = false;
    for (char c : text) {
        if (ascii_is_space((unsigned char)c)) { in_word = false; }
        else if (!in_word) { in_word = true; count++; }
    }
    return count;
}

// Prepare text for synthesis and compute frames_after_eos.
// Returns {prepared_text, eos_extra_frames}.
static std::pair<std::string, int> prepare_text(const std::string& raw, int cfg_eos_extra,
                                                bool append_terminal_punctuation,
                                                bool pad_short_text = true,
                                                int short_eos_frames = 5, int long_eos_frames = 3,
                                                bool verbatim_text = false) {
    if (verbatim_text) {
        // IPA punctuation, casing, combining marks and whitespace belong to
        // the model's frontend/tokenizer. Do not rewrite or pad them here.
        return {raw, cfg_eos_extra >= 0 ? cfg_eos_extra : 3};
    }
    std::string text = raw;
    
    // Strip characters the model can't speak
    std::string cleaned;
    cleaned.reserve(text.size());
    for (char c : text) {
        if (c == '"' || c == '`') continue;
        cleaned += c;
    }
    // Strip curly double quotes (UTF-8: " ")
    auto stripUtf8 = [](std::string& s, const char* seq) {
        size_t len = strlen(seq);
        size_t pos;
        while ((pos = s.find(seq)) != std::string::npos) s.erase(pos, len);
    };
    stripUtf8(cleaned, "\xe2\x80\x9c");  // "
    stripUtf8(cleaned, "\xe2\x80\x9d");  // "
    text = cleaned;
    
    // Strip apostrophes/quotes from edges only (preserve contractions like don't, it's)
    while (!text.empty() && (text.front() == '\'' || text.front() == '`')) text.erase(0, 1);
    while (!text.empty() && (text.back() == '\'' || text.back() == '`')) text.pop_back();
    // Curly apostrophes at edges (UTF-8: ' ')
    while (text.size() >= 3 && text.substr(0, 3) == "\xe2\x80\x98") text.erase(0, 3);
    while (text.size() >= 3 && text.substr(0, 3) == "\xe2\x80\x99") text.erase(0, 3);
    while (text.size() >= 3 && text.substr(text.size() - 3) == "\xe2\x80\x98") text.erase(text.size() - 3);
    while (text.size() >= 3 && text.substr(text.size() - 3) == "\xe2\x80\x99") text.erase(text.size() - 3);
    
    // Strip leading/trailing whitespace
    size_t start = text.find_first_not_of(" \t\n\r");
    size_t end = text.find_last_not_of(" \t\n\r");
    if (start == std::string::npos) return {"", cfg_eos_extra >= 0 ? cfg_eos_extra : 3};
    text = text.substr(start, end - start + 1);
    
    // Normalize whitespace
    for (auto& c : text) { if (c == '\n' || c == '\r') c = ' '; }
    
    int nwords = count_words(text);
    int eos_extra = cfg_eos_extra >= 0 ? cfg_eos_extra : ((nwords <= 4) ? short_eos_frames : long_eos_frames);
    
    // Capitalize first letter
    if (!text.empty() && ascii_is_lower((unsigned char)text[0]))
        text[0] = ascii_to_upper((unsigned char)text[0]);
    
    // Ensure ends with punctuation
    if (append_terminal_punctuation && !text.empty() && ascii_is_alnum((unsigned char)text.back()))
        text += '.';
    
    // Pad short text — model doesn't perform well with very few tokens
    if (pad_short_text && nwords < 5)
        text = "        " + text;  // 8 spaces, matching Python
    
    return {text, eos_extra};
}

static std::string prepare_tokenizer_input(const std::string& text, bool verbatim_text = false) {
    if (verbatim_text) {
        if (text.empty()) throw std::runtime_error("Empty text");
        return text;
    }
    size_t start = text.find_first_not_of(" \t\n\r");
    size_t end = text.find_last_not_of(" \t\n\r");
    if (start == std::string::npos) throw std::runtime_error("Empty text");
    std::string result = text.substr(start, end - start + 1);
    if (ascii_is_alnum((unsigned char)result.back())) result += ".";
    if (ascii_is_lower((unsigned char)result[0])) result[0] = ascii_to_upper((unsigned char)result[0]);
    return result;
}

// ════════════════════════════════════════════════════════════════════════════
// Profiler
// ════════════════════════════════════════════════════════════════════════════

struct Profiler {
    struct Timer {
        std::string name;
        double total_ms = 0;
        int count = 0;
        double min_ms = 1e9, max_ms = 0;
        
        void add(double ms) {
            total_ms += ms;
            count++;
            min_ms = std::min(min_ms, ms);
            max_ms = std::max(max_ms, ms);
        }
        double avg_ms() const { return count > 0 ? total_ms / count : 0; }
    };
    
    std::unordered_map<std::string, Timer> timers;
    bool enabled = false;
    
    class ScopedTimer {
        Profiler& prof;
        std::string name;
        std::chrono::high_resolution_clock::time_point start;
    public:
        ScopedTimer(Profiler& p, const std::string& n) : prof(p), name(n), start(std::chrono::high_resolution_clock::now()) {}
        ~ScopedTimer() {
            if (prof.enabled) {
                auto end = std::chrono::high_resolution_clock::now();
                double ms = std::chrono::duration<double, std::milli>(end - start).count();
                prof.timers[name].name = name;
                prof.timers[name].add(ms);
            }
        }
    };
    
    ScopedTimer time(const std::string& name) { return ScopedTimer(*this, name); }
    
    void report() const {
        std::cout << "\n========== PROFILING REPORT ==========\n";
        std::vector<std::pair<std::string, Timer>> sorted;
        for (const auto& [k, v] : timers) sorted.emplace_back(k, v);
        std::sort(sorted.begin(), sorted.end(), [](const auto& a, const auto& b) { return a.second.total_ms > b.second.total_ms; });
        
        std::cout << std::fixed << std::setprecision(3);
        std::cout << std::left << std::setw(35) << "Operation" 
                  << std::right << std::setw(10) << "Total(ms)"
                  << std::setw(10) << "Count"
                  << std::setw(10) << "Avg(ms)"
                  << std::setw(10) << "Min(ms)"
                  << std::setw(10) << "Max(ms)" << "\n";
        std::cout << std::string(85, '-') << "\n";
        
        for (const auto& [name, t] : sorted) {
            std::cout << std::left << std::setw(35) << name
                      << std::right << std::setw(10) << t.total_ms
                      << std::setw(10) << t.count
                      << std::setw(10) << t.avg_ms()
                      << std::setw(10) << t.min_ms
                      << std::setw(10) << t.max_ms << "\n";
        }
        std::cout << "=======================================\n";
    }
    
    void reset() { timers.clear(); }
};

static Profiler g_prof;

// ════════════════════════════════════════════════════════════════════════════
// Disk Cache
//
// Two layers of on-disk caching, both stored under voices/.cache/:
//
//   .emb files — Mimi encoder output (voice embedding).
//                Avoids re-encoding the same WAV file on every run.
//
//   .kv files  — Transformer KV state after voice conditioning.
//                Avoids re-running the expensive voice conditioning pass.
//                On cache hit, restoring a KV snapshot takes ~4ms vs
//                hundreds of ms for a full conditioning pass.
// ════════════════════════════════════════════════════════════════════════════

namespace cache {

static time_t get_mtime(const std::string& path) {
    struct stat st;
    if (stat(path.c_str(), &st) != 0) return 0;
    return st.st_mtime;
}

static bool mkdir_p(const std::string& path) {
    size_t pos = 0;
    while (pos < path.size()) {
        size_t slash = path.find('/', pos + 1);
        size_t bslash = path.find('\\', pos + 1);
        pos = std::min(slash, bslash);
        if (pos == std::string::npos) break;
        std::string sub = path.substr(0, pos);
        if (!sub.empty()) ptt_mkdir(sub.c_str());
    }
    return ptt_mkdir(path.c_str()) == 0 || errno == EEXIST;
}

// Derive cache file path: voices/.cache/{stem}.{ext}
// ext = "emb" for voice embeddings, "kv" for KV state snapshots
static std::string get_cache_path(const std::string& voices_dir, const std::string& voice_path, const char* ext = "emb") {
    std::string filename = voice_path;
    size_t slash = voice_path.find_last_of("/\\");
    if (slash != std::string::npos) filename = voice_path.substr(slash + 1);
    size_t dot = filename.rfind('.');
    if (dot != std::string::npos) filename = filename.substr(0, dot);
    return voices_dir + "/.cache/" + filename + "." + ext;
}

static bool is_cache_valid(const std::string& voice_path, const std::string& cache_path) {
    time_t voice_mtime = get_mtime(voice_path);
    time_t cache_mtime = get_mtime(cache_path);
    return cache_mtime > 0 && cache_mtime >= voice_mtime;
}

// ── Voice Embedding (.emb) Format ───────────────────────────────────────────
// [4B magic "EMB1"] [4B ndims] [ndims*8B shape] [numel*4B float data]

static constexpr uint32_t EMB_MAGIC = 0x31424D45; // "EMB1" little-endian

static bool save_embedding(const std::string& path, const std::vector<int64_t>& shape, const std::vector<float>& data) {
    size_t slash = path.find_last_of('/');
    if (slash != std::string::npos) {
        mkdir_p(path.substr(0, slash));
    }
    
    std::ofstream f(path, std::ios::binary);
    if (!f) return false;
    
    uint32_t magic = EMB_MAGIC;
    int32_t ndims = static_cast<int32_t>(shape.size());
    
    f.write(reinterpret_cast<const char*>(&magic), 4);
    f.write(reinterpret_cast<const char*>(&ndims), 4);
    f.write(reinterpret_cast<const char*>(shape.data()), ndims * sizeof(int64_t));
    f.write(reinterpret_cast<const char*>(data.data()), data.size() * sizeof(float));
    
    return f.good();
}

static bool load_embedding(const std::string& path, std::vector<int64_t>& shape, std::vector<float>& data) {
    std::ifstream f(path, std::ios::binary);
    if (!f) return false;
    
    uint32_t magic;
    int32_t ndims;
    
    f.read(reinterpret_cast<char*>(&magic), 4);
    if (magic != EMB_MAGIC) return false;
    
    f.read(reinterpret_cast<char*>(&ndims), 4);
    if (ndims <= 0 || ndims > 10) return false;
    
    shape.resize(ndims);
    f.read(reinterpret_cast<char*>(shape.data()), ndims * sizeof(int64_t));
    
    size_t numel = 1;
    for (int32_t i = 0; i < ndims; ++i) {
        if (shape[i] <= 0) return false;
        numel *= shape[i];
    }
    
    data.resize(numel);
    f.read(reinterpret_cast<char*>(data.data()), numel * sizeof(float));
    
    return f.good();
}

} // namespace cache

// ════════════════════════════════════════════════════════════════════════════
// ONNX Runtime Wrappers
// ════════════════════════════════════════════════════════════════════════════

static Ort::Env& get_ort_env() {
    static Ort::Env env(ORT_LOGGING_LEVEL_WARNING, "pocket_tts");
    return env;
}

// Convert std::string path to ORTCHAR_T string (wchar_t on Windows, char elsewhere)
static std::basic_string<ORTCHAR_T> to_ort_path(const std::string& s) {
#ifdef _WIN32
    int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, nullptr, 0);
    if (n <= 0) throw std::runtime_error("Failed to widen path: " + s);
    std::wstring w(n - 1, 0);
    MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, w.data(), n);
    return w;
#else
    return s;
#endif
}

static bool file_exists(const std::string& path) {
    std::ifstream file(path, std::ios::binary);
    return file.good();
}

// ── OrtSession ──────────────────────────────────────────────────────────────
// Thin wrapper around Ort::Session that caches input/output names and shapes.

class OrtSession {
    Ort::Session sess_;
    std::vector<std::string> in_names_, out_names_;
    std::vector<const char*> in_ptrs_, out_ptrs_;
    std::vector<std::vector<int64_t>> in_shapes_, out_shapes_;
    std::vector<ONNXTensorElementDataType> in_types_, out_types_;
    std::string name_;
    
public:
    OrtSession(Ort::Env& env, const std::string& path, const Ort::SessionOptions& opts, const std::string& name = "")
        : sess_(env, to_ort_path(path).c_str(), opts), name_(name.empty() ? path : name) {
        Ort::AllocatorWithDefaultOptions alloc;
        
        size_t num_in = sess_.GetInputCount();
        for (size_t i = 0; i < num_in; ++i) {
            auto n = sess_.GetInputNameAllocated(i, alloc);
            in_names_.push_back(n.get());
            auto ti = sess_.GetInputTypeInfo(i);
            auto tsi = ti.GetTensorTypeAndShapeInfo();
            in_shapes_.push_back(tsi.GetShape());
            in_types_.push_back(tsi.GetElementType());
        }
        
        size_t num_out = sess_.GetOutputCount();
        for (size_t i = 0; i < num_out; ++i) {
            auto n = sess_.GetOutputNameAllocated(i, alloc);
            out_names_.push_back(n.get());
            auto ti = sess_.GetOutputTypeInfo(i);
            auto tsi = ti.GetTensorTypeAndShapeInfo();
            out_shapes_.push_back(tsi.GetShape());
            out_types_.push_back(tsi.GetElementType());
        }
        
        for (const auto& n : in_names_) in_ptrs_.push_back(n.c_str());
        for (const auto& n : out_names_) out_ptrs_.push_back(n.c_str());
    }
    
    Ort::Session& session() { return sess_; }
    
    std::vector<Ort::Value> run(const std::vector<Ort::Value>& in) {
        auto _ = g_prof.time("run:" + name_);
        return sess_.Run(Ort::RunOptions{nullptr}, in_ptrs_.data(), in.data(), in.size(), out_ptrs_.data(), out_ptrs_.size());
    }
    
    void run_with_binding(Ort::IoBinding& binding) {
        auto _ = g_prof.time("run:" + name_);
        sess_.Run(Ort::RunOptions{nullptr}, binding);
    }
    
    void print_info() const {
        std::cout << "\n  Model: " << name_ << "\n";
        std::cout << "    Inputs (" << in_names_.size() << "):\n";
        for (size_t i = 0; i < in_names_.size(); ++i) {
            std::cout << "      [" << i << "] " << in_names_[i] << " : ";
            std::cout << type_str(in_types_[i]) << " ";
            print_shape(in_shapes_[i]);
            std::cout << "\n";
        }
        std::cout << "    Outputs (" << out_names_.size() << "):\n";
        for (size_t i = 0; i < out_names_.size(); ++i) {
            std::cout << "      [" << i << "] " << out_names_[i] << "\n";
        }
    }
    
    static std::string type_str(ONNXTensorElementDataType t) {
        switch (t) {
            case ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT: return "float32";
            case ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16: return "float16";
            case ONNX_TENSOR_ELEMENT_DATA_TYPE_INT8: return "int8";
            case ONNX_TENSOR_ELEMENT_DATA_TYPE_UINT8: return "uint8";
            case ONNX_TENSOR_ELEMENT_DATA_TYPE_INT32: return "int32";
            case ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64: return "int64";
            case ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL: return "bool";
            default: return "type(" + std::to_string(t) + ")";
        }
    }
    
    static void print_shape(const std::vector<int64_t>& shape) {
        std::cout << "[";
        for (size_t i = 0; i < shape.size(); ++i) {
            if (i > 0) std::cout << ", ";
            if (shape[i] < 0) std::cout << "?";
            else std::cout << shape[i];
        }
        std::cout << "]";
    }
    
    const std::string& name() const { return name_; }
    const std::vector<std::string>& input_names() const { return in_names_; }
    const std::vector<std::string>& output_names() const { return out_names_; }
    const std::vector<std::vector<int64_t>>& input_shapes() const { return in_shapes_; }
    const std::vector<std::vector<int64_t>>& output_shapes() const { return out_shapes_; }
    const std::vector<ONNXTensorElementDataType>& input_types() const { return in_types_; }
    const std::vector<ONNXTensorElementDataType>& output_types() const { return out_types_; }
};

// ── StateBufferIO ───────────────────────────────────────────────────────────
// Manages the stateful inputs/outputs of the autoregressive transformer.
//
// The flow_lm_main model has ~60 state tensors (KV cache layers) that must
// be fed back as inputs on each step. This struct:
//
//   1. Double-buffers all state tensors so the output of step N becomes the
//      input of step N+1 without copying (just swap the buffer index).
//   2. Handles mixed types (float32, int64, bool) across state tensors.
//   3. Supports both fixed-size and dynamic-size states.
//   4. Provides Snapshot (fast in-memory) and DiskSnapshot (serialized blob)
//      for caching voice-conditioned KV state across runs.

struct StateBufferIO {
    std::vector<std::vector<float>> f32[2];
    std::vector<std::vector<int64_t>> i64[2];
    std::vector<std::vector<uint8_t>> b8[2];
    std::vector<std::vector<uint16_t>> f16[2];  // fp16 KV caches
    std::vector<std::vector<int64_t>> shapes;
    std::vector<std::vector<int64_t>> init_shapes;
    std::vector<ONNXTensorElementDataType> types;
    std::vector<std::string> names;
    std::vector<bool> is_dynamic;
    std::vector<bool> single_buffered;
    int current_buf = 0;
    
    void init(OrtSession& s, bool single_buffer_large_f32_cache = false) {
        const auto& in_names = s.input_names();
        const auto& in_shapes = s.input_shapes();
        const auto& in_types = s.input_types();
        
        for (size_t i = 0; i < in_names.size(); ++i) {
            if (in_names[i].find("state_") != 0) continue;
            names.push_back(in_names[i]);
            
            std::vector<int64_t> sh;
            bool dynamic = false;
            for (auto d : in_shapes[i]) {
                if (d <= 0) dynamic = true;
                sh.push_back(d > 0 ? d : 0);
            }
            shapes.push_back(sh);
            types.push_back(in_types[i]);
            is_dynamic.push_back(dynamic);
            
            size_t sz = 1;
            for (auto d : sh) sz *= (d > 0 ? d : 1);
            size_t alloc = dynamic ? 0 : sz;
            bool single = in_types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16;
            if (single_buffer_large_f32_cache &&
                in_types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT &&
                !dynamic && sh.size() == 5 && sh[0] == 2 && sh[1] == 1 &&
                (sh[2] == 1000 || sh[3] == 1000)) {
                single = true;
            }
            single_buffered.push_back(single);
            
            for (int b = 0; b < 2; ++b) {
                if (in_types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) {
                    i64[b].push_back(std::vector<int64_t>(alloc, 0));
                    f32[b].push_back({}); f16[b].push_back({}); b8[b].push_back({});
                } else if (in_types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) {
                    b8[b].push_back(std::vector<uint8_t>(alloc, 0));
                    f32[b].push_back({}); f16[b].push_back({}); i64[b].push_back({});
                } else if (in_types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
                    // Single-buffered: only buffer 0 is allocated.
                    // Both input and output bind to buffer 0, enabling in-place scatter.
                    f16[b].push_back(b == 0 ? std::vector<uint16_t>(alloc, 0) : std::vector<uint16_t>());
                    f32[b].push_back({}); i64[b].push_back({}); b8[b].push_back({});
                } else {
                    f32[b].push_back(single && b != 0 ? std::vector<float>() : std::vector<float>(alloc, 0.0f));
                    f16[b].push_back({}); i64[b].push_back({}); b8[b].push_back({});
                }
            }
        }
        
        init_shapes = shapes;
    }
    
    int in_buf() const { return current_buf; }
    int out_buf() const { return 1 - current_buf; }
    void swap() { current_buf = 1 - current_buf; }
    int data_buf(size_t state_idx, int preferred) const {
        return single_buffered[state_idx] ? 0 : preferred;
    }
    
    // Reset all state buffers to zero without freeing/reallocating.
    // Ideal for fixed-size state models (e.g. Mimi decoder) where the
    // buffer sizes never change between runs.
    void reset() {
        current_buf = 0;
        size_t n = names.size();
        for (size_t i = 0; i < n; ++i) {
            for (int b = 0; b < 2; ++b) {
                if (is_dynamic[i]) {
                    f32[b][i].clear(); f16[0][i].clear();
                    i64[b][i].clear(); b8[b][i].clear();
                } else {
                    std::fill(f32[b][i].begin(), f32[b][i].end(), 0.0f);
                    std::fill(f16[0][i].begin(), f16[0][i].end(), uint16_t(0));
                    std::fill(i64[b][i].begin(), i64[b][i].end(), int64_t(0));
                    std::fill(b8[b][i].begin(), b8[b][i].end(), uint8_t(0));
                }
            }
        }
    }
    
    Ort::Value create_input_value(size_t state_idx, Ort::MemoryInfo& mem) {
        auto t = types[state_idx];
        // FP16 KV caches use single-buffered mode (always buffer 0) to enable
        // in-place scatter — ORT skips the bulk copy when src == dst.
        int b = data_buf(state_idx, in_buf());
        auto& sh = shapes[state_idx];
        if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) {
            return Ort::Value::CreateTensor<int64_t>(mem, i64[b][state_idx].data(), i64[b][state_idx].size(), 
                                                      sh.data(), sh.size());
        } else if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) {
            return Ort::Value::CreateTensor<bool>(mem, reinterpret_cast<bool*>(b8[b][state_idx].data()), 
                                                   b8[b][state_idx].size(), sh.data(), sh.size());
        } else if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
            return Ort::Value::CreateTensor<Ort::Float16_t>(mem, reinterpret_cast<Ort::Float16_t*>(f16[0][state_idx].data()),
                                                             f16[0][state_idx].size(), sh.data(), sh.size());
        } else {
            return Ort::Value::CreateTensor<float>(mem, f32[b][state_idx].data(), f32[b][state_idx].size(),
                                                    sh.data(), sh.size());
        }
    }
    
    Ort::Value create_output_value(size_t state_idx, Ort::MemoryInfo& mem) {
        auto t = types[state_idx];
        int b = data_buf(state_idx, out_buf());
        auto& sh = shapes[state_idx];
        if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) {
            return Ort::Value::CreateTensor<int64_t>(mem, i64[b][state_idx].data(), i64[b][state_idx].size(),
                                                      sh.data(), sh.size());
        } else if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) {
            return Ort::Value::CreateTensor<bool>(mem, reinterpret_cast<bool*>(b8[b][state_idx].data()),
                                                   b8[b][state_idx].size(), sh.data(), sh.size());
        } else if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
            return Ort::Value::CreateTensor<Ort::Float16_t>(mem, reinterpret_cast<Ort::Float16_t*>(f16[0][state_idx].data()),
                                                             f16[0][state_idx].size(), sh.data(), sh.size());
        } else {
            return Ort::Value::CreateTensor<float>(mem, f32[b][state_idx].data(), f32[b][state_idx].size(),
                                                    sh.data(), sh.size());
        }
    }
    
    void copy_from_output(size_t state_idx, Ort::Value& val) {
        auto t = types[state_idx];
        int b = data_buf(state_idx, out_buf());
        auto info = val.GetTensorTypeAndShapeInfo();
        shapes[state_idx] = info.GetShape();
        size_t out_size = info.GetElementCount();
        
        if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) {
            auto* src = val.GetTensorData<int64_t>();
            i64[b][state_idx].assign(src, src + out_size);
        } else if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) {
            auto* src = reinterpret_cast<const uint8_t*>(val.GetTensorData<bool>());
            b8[b][state_idx].assign(src, src + out_size);
        } else if (t == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
            auto* src = reinterpret_cast<const uint16_t*>(val.GetTensorData<Ort::Float16_t>());
            f16[0][state_idx].assign(src, src + out_size);
        } else {
            auto* src = val.GetTensorData<float>();
            f32[b][state_idx].assign(src, src + out_size);
        }
    }

    void copy_delta_f32(size_t state_idx, int64_t old_step, int64_t new_step, Ort::Value& val) {
        if (types[state_idx] != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT)
            throw std::runtime_error("Delta KV output is not float32");
        const auto delta_shape = val.GetTensorTypeAndShapeInfo().GetShape();
        const auto& full_shape = init_shapes[state_idx];
        if (delta_shape.size() != 5 || full_shape.size() != 5 ||
            delta_shape[0] != 2 || delta_shape[1] != 1 ||
            full_shape[0] != 2 || full_shape[1] != 1)
            throw std::runtime_error("Unexpected delta KV output shape");

        int capacity_axis = full_shape[2] == 1000 ? 2 : (full_shape[3] == 1000 ? 3 : -1);
        if (capacity_axis < 0) throw std::runtime_error("Delta KV cache capacity axis not found");
        const int64_t length = new_step - old_step;
        if (length <= 0 || length > full_shape[capacity_axis] ||
            delta_shape[capacity_axis] != length)
            throw std::runtime_error("Delta KV step range is invalid");
        for (int d = 0; d < 5; ++d)
            if (d != capacity_axis && full_shape[d] != delta_shape[d])
                throw std::runtime_error("Delta KV output does not match full cache shape");

        auto& destination = f32[0][state_idx];
        destination.resize(calc_numel(full_shape), 0.0f);
        const float* source = val.GetTensorData<float>();
        const int64_t capacity = full_shape[capacity_axis];
        int64_t inner = 1, outer = 1;
        for (int d = capacity_axis + 1; d < 5; ++d) inner *= full_shape[d];
        for (int d = 0; d < capacity_axis; ++d) outer *= full_shape[d];
        const int64_t delta_stride = length * inner;
        const int64_t full_stride = capacity * inner;
        int64_t start = old_step % capacity;
        if (start < 0) start += capacity;
        for (int64_t o = 0; o < outer; ++o) {
            const float* src = source + o * delta_stride;
            float* dst = destination.data() + o * full_stride;
            if (start + length <= capacity) {
                std::memcpy(dst + start * inner, src, delta_stride * sizeof(float));
            } else {
                const int64_t first = capacity - start;
                std::memcpy(dst + start * inner, src, first * inner * sizeof(float));
                std::memcpy(dst, src + first * inner, (length - first) * inner * sizeof(float));
            }
        }
        shapes[state_idx] = full_shape;
    }

    void copy_delta_f16(size_t state_idx, int64_t old_step, int64_t new_step, Ort::Value& val) {
        if (types[state_idx] != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16)
            throw std::runtime_error("Delta KV output is not float16");
        const auto delta_shape = val.GetTensorTypeAndShapeInfo().GetShape();
        const auto& full_shape = init_shapes[state_idx];
        if (delta_shape.size() != 5 || full_shape.size() != 5 ||
            delta_shape[0] != 2 || delta_shape[1] != 1 ||
            full_shape[0] != 2 || full_shape[1] != 1)
            throw std::runtime_error("Unexpected FP16 delta KV output shape");

        int capacity_axis = full_shape[2] == 1000 ? 2 : (full_shape[3] == 1000 ? 3 : -1);
        if (capacity_axis < 0) throw std::runtime_error("FP16 delta KV cache capacity axis not found");
        const int64_t length = new_step - old_step;
        if (length <= 0 || length > full_shape[capacity_axis] ||
            delta_shape[capacity_axis] != length)
            throw std::runtime_error("FP16 delta KV step range is invalid");
        for (int d = 0; d < 5; ++d)
            if (d != capacity_axis && full_shape[d] != delta_shape[d])
                throw std::runtime_error("FP16 delta KV output does not match full cache shape");

        auto& destination = f16[0][state_idx];
        destination.resize(calc_numel(full_shape), uint16_t(0));
        const auto* source = reinterpret_cast<const uint16_t*>(val.GetTensorData<Ort::Float16_t>());
        const int64_t capacity = full_shape[capacity_axis];
        int64_t inner = 1, outer = 1;
        for (int d = capacity_axis + 1; d < 5; ++d) inner *= full_shape[d];
        for (int d = 0; d < capacity_axis; ++d) outer *= full_shape[d];
        const int64_t delta_stride = length * inner;
        const int64_t full_stride = capacity * inner;
        int64_t start = old_step % capacity;
        if (start < 0) start += capacity;
        for (int64_t o = 0; o < outer; ++o) {
            const uint16_t* src = source + o * delta_stride;
            uint16_t* dst = destination.data() + o * full_stride;
            if (start + length <= capacity) {
                std::memcpy(dst + start * inner, src, delta_stride * sizeof(uint16_t));
            } else {
                const int64_t first = capacity - start;
                std::memcpy(dst + start * inner, src, first * inner * sizeof(uint16_t));
                std::memcpy(dst, src + first * inner, (length - first) * inner * sizeof(uint16_t));
            }
        }
        shapes[state_idx] = full_shape;
    }
    
    // ── DiskSnapshot ────────────────────────────────────────────────────────
    // Serialized blob for persisting KV state to disk (.kv files).
    // Format: [4B current_buf] [4B num_states] then per-state:
    //         [4B ndims] [ndims*8B shape] [4B type] [8B data_bytes] [data]
    
    struct DiskSnapshot {
        std::vector<uint8_t> blob;
        static constexpr uint32_t MAGIC = 0x3143564B;  // "KVC1" little-endian
        
        bool save_to_disk(const std::string& path) const {
            size_t slash = path.find_last_of('/');
            if (slash != std::string::npos) cache::mkdir_p(path.substr(0, slash));
            std::ofstream f(path, std::ios::binary);
            if (!f) return false;
            uint32_t magic = MAGIC;
            uint64_t sz = blob.size();
            f.write(reinterpret_cast<const char*>(&magic), 4);
            f.write(reinterpret_cast<const char*>(&sz), 8);
            f.write(reinterpret_cast<const char*>(blob.data()), blob.size());
            return f.good();
        }

        bool save_to_disk_atomic(const std::string& path) const {
            const std::string temporary = path + ".tmp";
            std::remove(temporary.c_str());
            if (!save_to_disk(temporary)) {
                std::remove(temporary.c_str());
                return false;
            }
#ifdef _WIN32
            if (!MoveFileExA(temporary.c_str(), path.c_str(),
                             MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
                std::remove(temporary.c_str());
                return false;
            }
#else
            if (std::rename(temporary.c_str(), path.c_str()) != 0) {
                std::remove(temporary.c_str());
                return false;
            }
#endif
            return true;
        }
        
        bool load_from_disk(const std::string& path) {
            std::ifstream f(path, std::ios::binary);
            if (!f) return false;
            uint32_t magic;
            uint64_t sz;
            f.read(reinterpret_cast<char*>(&magic), 4);
            if (magic != MAGIC) return false;
            f.read(reinterpret_cast<char*>(&sz), 8);
            if (sz == 0 || sz > 200 * 1024 * 1024) return false;
            blob.resize(sz);
            f.read(reinterpret_cast<char*>(blob.data()), sz);
            return f.good();
        }
    };
    
    // ── Snapshot ─────────────────────────────────────────────────────────────
    // Fast in-memory snapshot: all state data packed into contiguous buffers.
    // Restoring is a bulk memcpy into pre-sized buffers (~1ms for 60 states).
    
    struct Snapshot {
        std::vector<float> f32_data;
        std::vector<int64_t> i64_data;
        std::vector<uint8_t> b8_data;
        std::vector<uint16_t> f16_data;
        std::vector<size_t> f32_offsets;
        std::vector<size_t> i64_offsets;
        std::vector<size_t> b8_offsets;
        std::vector<size_t> f16_offsets;
        std::vector<std::vector<int64_t>> shapes;
        int current_buf;
    };
    
    Snapshot take_snapshot(bool compact_prefix = true) const {
        Snapshot snap;
        int b = in_buf();
        size_t n = names.size();
        snap.shapes.resize(n);
        snap.current_buf = current_buf;
        
        // Detect sliceable KV cache states: large float32 or float16 buffers
        // paired with an int64 position counter at i+1 or i+2.
        struct SliceInfo { int seq_dim; int64_t used; };
        std::vector<SliceInfo> slices(n, {-1, -1});
        
        for (size_t i = 0; compact_prefix && i < n; ++i) {
            int fb = data_buf(i, b);
            bool is_f32 = types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT && f32[fb][i].size() >= 10000;
            bool is_f16 = types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16 && f16[0][i].size() >= 10000;
            if (!is_f32 && !is_f16) continue;
            
            int seq_dim = -1;
            for (size_t d = 0; d < shapes[i].size(); ++d) {
                if (shapes[i][d] == 1000) { seq_dim = (int)d; break; }
            }
            if (seq_dim < 0) continue;
            
            for (size_t j = 1; j <= 2 && i + j < n; ++j) {
                if (types[i + j] == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64 &&
                    i64[b][i + j].size() == 1 && i64[b][i + j][0] > 0 && i64[b][i + j][0] <= 1000) {
                    slices[i] = {seq_dim, i64[b][i + j][0]};
                    break;
                }
            }
        }
        
        // Compute total sizes with slicing
        size_t total_f32 = 0, total_i64 = 0, total_b8 = 0, total_f16 = 0;
        for (size_t i = 0; i < n; ++i) {
            if (slices[i].seq_dim >= 0) {
                auto sh = shapes[i];
                sh[slices[i].seq_dim] = slices[i].used;
                snap.shapes[i] = sh;
                size_t numel = 1;
                for (auto d : sh) numel *= (d > 0 ? d : 1);
                if (types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) total_f16 += numel;
                else total_f32 += numel;
            } else {
                snap.shapes[i] = shapes[i];
                total_f32 += f32[data_buf(i, b)][i].size();
                total_f16 += f16[0][i].size();
            }
            total_i64 += i64[b][i].size();
            total_b8 += b8[b][i].size();
        }
        
        snap.f32_data.resize(total_f32);
        snap.i64_data.resize(total_i64);
        snap.b8_data.resize(total_b8);
        snap.f16_data.resize(total_f16);
        snap.f32_offsets.resize(n + 1);
        snap.i64_offsets.resize(n + 1);
        snap.b8_offsets.resize(n + 1);
        snap.f16_offsets.resize(n + 1);
        
        size_t fo = 0, io = 0, bo = 0, ho = 0;
        for (size_t i = 0; i < n; ++i) {
            snap.f32_offsets[i] = fo;
            snap.i64_offsets[i] = io;
            snap.b8_offsets[i] = bo;
            snap.f16_offsets[i] = ho;
            
            if (slices[i].seq_dim >= 0) {
                int sd = slices[i].seq_dim;
                int64_t N = slices[i].used;
                int64_t outer = 1;
                for (int d = 0; d < sd; ++d) outer *= shapes[i][d];
                int64_t inner = 1;
                for (size_t d = sd + 1; d < shapes[i].size(); ++d) inner *= shapes[i][d];
                int64_t old_stride = shapes[i][sd] * inner;
                int64_t new_stride = N * inner;
                
                if (types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
                    const uint16_t* src = f16[0][i].data();
                    uint16_t* dst = snap.f16_data.data() + ho;
                    for (int64_t o = 0; o < outer; ++o)
                        memcpy(dst + o * new_stride, src + o * old_stride, new_stride * sizeof(uint16_t));
                    ho += outer * new_stride;
                } else {
                    const float* src = f32[data_buf(i, b)][i].data();
                    float* dst = snap.f32_data.data() + fo;
                    for (int64_t o = 0; o < outer; ++o)
                        memcpy(dst + o * new_stride, src + o * old_stride, new_stride * sizeof(float));
                    fo += outer * new_stride;
                }
            } else {
                int fb = data_buf(i, b);
                if (!f32[fb][i].empty()) { memcpy(snap.f32_data.data() + fo, f32[fb][i].data(), f32[fb][i].size() * sizeof(float)); fo += f32[fb][i].size(); }
                if (!f16[0][i].empty()) { memcpy(snap.f16_data.data() + ho, f16[0][i].data(), f16[0][i].size() * sizeof(uint16_t)); ho += f16[0][i].size(); }
            }
            
            if (!i64[b][i].empty()) { memcpy(snap.i64_data.data() + io, i64[b][i].data(), i64[b][i].size() * sizeof(int64_t)); io += i64[b][i].size(); }
            if (!b8[b][i].empty()) { memcpy(snap.b8_data.data() + bo, b8[b][i].data(), b8[b][i].size()); bo += b8[b][i].size(); }
        }
        snap.f32_offsets[n] = fo;
        snap.i64_offsets[n] = io;
        snap.b8_offsets[n] = bo;
        snap.f16_offsets[n] = ho;
        
        return snap;
    }
    
    void restore_snapshot(const Snapshot& snap) {
        current_buf = snap.current_buf;
        int b = in_buf();
        size_t n = names.size();
        
        for (size_t i = 0; i < n; ++i) {
            size_t f32_off = snap.f32_offsets[i], f32_end = snap.f32_offsets[i + 1];
            size_t f16_off = snap.f16_offsets[i], f16_end = snap.f16_offsets[i + 1];
            size_t i64_off = snap.i64_offsets[i], i64_end = snap.i64_offsets[i + 1];
            size_t b8_off  = snap.b8_offsets[i],  b8_end  = snap.b8_offsets[i + 1];
            
            bool has_f32 = f32_end > f32_off;
            bool has_f16 = f16_end > f16_off;
            bool sliced = (snap.shapes[i] != init_shapes[i]) && (has_f32 || has_f16);
            
            if (sliced) {
                size_t full_size = 1;
                for (auto d : init_shapes[i]) full_size *= (d > 0 ? d : 1);
                
                int sd = -1;
                for (size_t d = 0; d < init_shapes[i].size(); ++d) {
                    if (snap.shapes[i][d] != init_shapes[i][d]) { sd = (int)d; break; }
                }
                
                if (has_f16) {
                    f16[0][i].resize(full_size);
                    if (sd >= 0) {
                        int64_t N = snap.shapes[i][sd];
                        int64_t outer = 1;
                        for (int d = 0; d < sd; ++d) outer *= init_shapes[i][d];
                        int64_t inner = 1;
                        for (size_t d = sd + 1; d < init_shapes[i].size(); ++d) inner *= init_shapes[i][d];
                        int64_t full_stride = init_shapes[i][sd] * inner;
                        int64_t slice_stride = N * inner;
                        const uint16_t* src = snap.f16_data.data() + f16_off;
                        uint16_t* dst = f16[0][i].data();
                        for (int64_t o = 0; o < outer; ++o)
                            memcpy(dst + o * full_stride, src + o * slice_stride, slice_stride * sizeof(uint16_t));
                    }
                } else {
                    int fb = data_buf(i, b);
                    f32[fb][i].resize(full_size);
                    if (sd >= 0) {
                        int64_t N = snap.shapes[i][sd];
                        int64_t outer = 1;
                        for (int d = 0; d < sd; ++d) outer *= init_shapes[i][d];
                        int64_t inner = 1;
                        for (size_t d = sd + 1; d < init_shapes[i].size(); ++d) inner *= init_shapes[i][d];
                        int64_t full_stride = init_shapes[i][sd] * inner;
                        int64_t slice_stride = N * inner;
                        const float* src = snap.f32_data.data() + f32_off;
                        float* dst = f32[fb][i].data();
                        for (int64_t o = 0; o < outer; ++o)
                            memcpy(dst + o * full_stride, src + o * slice_stride, slice_stride * sizeof(float));
                    }
                }
            } else {
                f32[data_buf(i, b)][i].assign(snap.f32_data.begin() + f32_off, snap.f32_data.begin() + f32_end);
                f16[0][i].assign(snap.f16_data.begin() + f16_off, snap.f16_data.begin() + f16_end);
            }
            
            i64[b][i].assign(snap.i64_data.begin() + i64_off, snap.i64_data.begin() + i64_end);
            b8[b][i].assign(snap.b8_data.begin() + b8_off, snap.b8_data.begin() + b8_end);
        }
        
        shapes = init_shapes;
    }
    
    DiskSnapshot snapshot_to_disk(const Snapshot& snap) const {
        DiskSnapshot ds;
        size_t n = names.size();
        
        size_t total = 8;
        for (size_t i = 0; i < n; ++i) {
            size_t f32_count = snap.f32_offsets[i + 1] - snap.f32_offsets[i];
            size_t f16_count = snap.f16_offsets[i + 1] - snap.f16_offsets[i];
            size_t i64_count = snap.i64_offsets[i + 1] - snap.i64_offsets[i];
            size_t b8_count = snap.b8_offsets[i + 1] - snap.b8_offsets[i];
            total += 4 + snap.shapes[i].size() * 8 + 4 + 8;
            if (types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) total += i64_count * 8;
            else if (types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) total += b8_count;
            else if (types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) total += f16_count * 2;
            else total += f32_count * 4;
        }
        
        ds.blob.resize(total);
        uint8_t* p = ds.blob.data();
        auto write = [&](const void* src, size_t bytes) { memcpy(p, src, bytes); p += bytes; };
        
        int32_t cb = snap.current_buf, ns = int32_t(n);
        write(&cb, 4); write(&ns, 4);
        
        for (size_t i = 0; i < n; ++i) {
            int32_t ndims = int32_t(snap.shapes[i].size());
            int32_t type = int32_t(types[i]);
            write(&ndims, 4);
            write(snap.shapes[i].data(), ndims * 8);
            write(&type, 4);
            
            size_t f32_count = snap.f32_offsets[i + 1] - snap.f32_offsets[i];
            size_t f16_count = snap.f16_offsets[i + 1] - snap.f16_offsets[i];
            size_t i64_count = snap.i64_offsets[i + 1] - snap.i64_offsets[i];
            size_t b8_count = snap.b8_offsets[i + 1] - snap.b8_offsets[i];
            
            int64_t data_bytes;
            if (types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) {
                data_bytes = i64_count * 8; write(&data_bytes, 8);
                write(snap.i64_data.data() + snap.i64_offsets[i], data_bytes);
            } else if (types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) {
                data_bytes = b8_count; write(&data_bytes, 8);
                write(snap.b8_data.data() + snap.b8_offsets[i], data_bytes);
            } else if (types[i] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
                data_bytes = f16_count * 2; write(&data_bytes, 8);
                write(snap.f16_data.data() + snap.f16_offsets[i], data_bytes);
            } else {
                data_bytes = f32_count * 4; write(&data_bytes, 8);
                write(snap.f32_data.data() + snap.f32_offsets[i], data_bytes);
            }
        }
        return ds;
    }
    
    void restore_from_disk(const DiskSnapshot& ds) {
        const uint8_t* p = ds.blob.data();
        auto read = [&](void* dst, size_t bytes) { memcpy(dst, p, bytes); p += bytes; };
        
        int32_t cb, ns;
        read(&cb, 4); read(&ns, 4);
        current_buf = cb;
        int b = in_buf();
        
        for (int32_t i = 0; i < ns; ++i) {
            int32_t ndims, type;
            int64_t data_bytes;
            read(&ndims, 4);
            std::vector<int64_t> loaded_shape(ndims);
            read(loaded_shape.data(), ndims * 8);
            read(&type, 4);
            read(&data_bytes, 8);
            
            if (type == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) {
                size_t count = data_bytes / 8;
                auto* src = reinterpret_cast<const int64_t*>(p);
                i64[b][i].assign(src, src + count);
                p += data_bytes;
            } else if (type == ONNX_TENSOR_ELEMENT_DATA_TYPE_BOOL) {
                b8[b][i].assign(p, p + data_bytes);
                p += data_bytes;
            } else if (type == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) {
                bool sliced = !init_shapes.empty() && loaded_shape != init_shapes[i];
                if (sliced) {
                    size_t full_size = 1;
                    for (auto d : init_shapes[i]) full_size *= (d > 0 ? d : 1);
                    f16[0][i].resize(full_size);
                    int sd = -1;
                    for (size_t d = 0; d < init_shapes[i].size(); ++d) {
                        if (loaded_shape[d] != init_shapes[i][d]) { sd = (int)d; break; }
                    }
                    if (sd >= 0) {
                        int64_t N = loaded_shape[sd];
                        int64_t outer = 1;
                        for (int d = 0; d < sd; ++d) outer *= init_shapes[i][d];
                        int64_t inner = 1;
                        for (size_t d = sd + 1; d < init_shapes[i].size(); ++d) inner *= init_shapes[i][d];
                        int64_t full_stride = init_shapes[i][sd] * inner;
                        int64_t slice_stride = N * inner;
                        const uint16_t* src = reinterpret_cast<const uint16_t*>(p);
                        uint16_t* dst = f16[0][i].data();
                        for (int64_t o = 0; o < outer; ++o)
                            memcpy(dst + o * full_stride, src + o * slice_stride, slice_stride * sizeof(uint16_t));
                    }
                    p += data_bytes;
                } else {
                    size_t count = data_bytes / 2;
                    auto* src = reinterpret_cast<const uint16_t*>(p);
                    f16[0][i].assign(src, src + count);
                    p += data_bytes;
                }
            } else {
                bool sliced = !init_shapes.empty() && loaded_shape != init_shapes[i];
                int fb = data_buf(i, b);
                if (sliced) {
                    size_t full_size = 1;
                    for (auto d : init_shapes[i]) full_size *= (d > 0 ? d : 1);
                    f32[fb][i].resize(full_size);
                    int sd = -1;
                    for (size_t d = 0; d < init_shapes[i].size(); ++d) {
                        if (loaded_shape[d] != init_shapes[i][d]) { sd = (int)d; break; }
                    }
                    if (sd >= 0) {
                        int64_t N = loaded_shape[sd];
                        int64_t outer = 1;
                        for (int d = 0; d < sd; ++d) outer *= init_shapes[i][d];
                        int64_t inner = 1;
                        for (size_t d = sd + 1; d < init_shapes[i].size(); ++d) inner *= init_shapes[i][d];
                        int64_t full_stride = init_shapes[i][sd] * inner;
                        int64_t slice_stride = N * inner;
                        const float* src = reinterpret_cast<const float*>(p);
                        float* dst = f32[fb][i].data();
                        for (int64_t o = 0; o < outer; ++o)
                            memcpy(dst + o * full_stride, src + o * slice_stride, slice_stride * sizeof(float));
                    }
                    p += data_bytes;
                } else {
                    size_t count = data_bytes / 4;
                    auto* src = reinterpret_cast<const float*>(p);
                    f32[fb][i].assign(src, src + count);
                    p += data_bytes;
                }
            }
        }
        
        shapes = init_shapes;
    }
};

// ── StatefulRunner ──────────────────────────────────────────────────────────
// Combines an OrtSession with a StateBufferIO and an IoBinding to run the
// autoregressive model efficiently. Non-state inputs are passed in per-step;
// state inputs/outputs are managed automatically via double-buffering.
//
// FP16 KV caches use single-buffered mode (both input and output bound to
// buffer 0) so ORT can do in-place ScatterElements without copying ~24MB.
// After each run, we verify ORT actually wrote to our buffer. If it used
// an internal temporary instead (ORT memory planner bug), we copy just the
// newly written positions (~2KB per cache) as a correctness fallback.

class StatefulRunner {
    OrtSession& sess_;
    Ort::MemoryInfo mem_;
    StateBufferIO state_;
    std::unique_ptr<Ort::IoBinding> binding_;
    
    // FP16 writeback fixup: detects when ORT ignores pre-bound output buffer
    // and copies just the modified cache positions from ORT's temp to ours.
    struct FP16Fixup {
        size_t output_idx;     // position in GetOutputValues()
        size_t state_idx;      // index in state_.f16[0]
        size_t step_state_idx; // state index of the associated step counter
        int64_t per_pos;       // elements per seq position (H * D)
        int64_t capacity;      // cache seq dim
    };
    std::vector<FP16Fixup> fp16_fixups_;
    std::vector<std::pair<size_t, size_t>> delta_out_states_;
    std::vector<bool> delta_kv_state_;
    std::vector<size_t> delta_step_state_;
    bool delta_kv_outputs_ = false;
    bool single_buffer_large_f32_cache_ = false;
    bool compact_snapshots_ = true;

    void discover_delta_kv_states() {
        delta_kv_state_.assign(state_.names.size(), false);
        delta_step_state_.assign(state_.names.size(), size_t(-1));
        if (!delta_kv_outputs_) return;
        const auto& out_names = sess_.output_names();
        const auto& out_shapes = sess_.output_shapes();
        const auto& out_types = sess_.output_types();
        auto is_delta_output = [&](size_t state_idx, int capacity_axis) {
            const std::string wanted = "out_" + state_.names[state_idx];
            for (size_t oi = 0; oi < out_names.size(); ++oi) {
                if (out_names[oi] != wanted || out_types[oi] != state_.types[state_idx]) continue;
                const auto& full = state_.init_shapes[state_idx];
                const auto& delta = out_shapes[oi];
                if (delta.size() != full.size()) return false;
                for (size_t d = 0; d < full.size(); ++d) {
                    if (static_cast<int>(d) == capacity_axis) {
                        if (delta[d] == full[d]) return false;
                    } else if (delta[d] > 0 && delta[d] != full[d]) return false;
                }
                return true;
            }
            return false;
        };
        for (size_t i = 0; i + 1 < state_.names.size(); ++i) {
            const auto& sh = state_.init_shapes[i];
            if ((state_.types[i] != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT &&
                 state_.types[i] != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) ||
                sh.size() != 5 || sh[0] != 2 || sh[1] != 1) continue;
            if (sh[2] == 1000 && i + 2 < state_.names.size() &&
                state_.types[i + 2] == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64 &&
                is_delta_output(i, 2)) {
                delta_kv_state_[i] = true;
                delta_step_state_[i] = i + 2;
            } else if (sh[3] == 1000 &&
                       state_.types[i + 1] == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64 &&
                       is_delta_output(i, 3)) {
                delta_kv_state_[i] = true;
                delta_step_state_[i] = i + 1;
            }
        }
    }
    
public:
    StatefulRunner(OrtSession& sess, bool delta_kv_outputs = false,
                   bool single_buffer_large_f32_cache = false)
        : sess_(sess), mem_(Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault)),
          delta_kv_outputs_(delta_kv_outputs),
          single_buffer_large_f32_cache_(single_buffer_large_f32_cache) {
        state_.init(sess, delta_kv_outputs_ || single_buffer_large_f32_cache_);
        binding_ = std::make_unique<Ort::IoBinding>(sess_.session());
        discover_delta_kv_states();
        
        // Discover full-state fp16 cache → step counter associations.
        // FP16 states come in K/V pairs, each followed by an int64 step/offset.
        struct AttnLayer { size_t k, v, step; };
        std::vector<AttnLayer> layers;
        for (size_t i = 0; !delta_kv_outputs_ && i < state_.names.size(); ++i) {
            if (state_.types[i] != ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) continue;
            AttnLayer l{};
            l.k = i;
            for (size_t j = i + 1; j < state_.names.size(); ++j)
                if (state_.types[j] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16) { l.v = j; break; }
            for (size_t j = l.v + 1; j < state_.names.size(); ++j)
                if (state_.types[j] == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64) { l.step = j; break; }
            layers.push_back(l);
            i = l.v; // skip V, already paired
        }
        
        // Map state indices to output indices
        std::unordered_map<size_t, size_t> state_to_output;
        const auto& out_names = sess_.output_names();
        size_t si = 0;
        for (size_t i = 0; i < out_names.size(); ++i)
            if (out_names[i].find("out_state_") == 0) state_to_output[si++] = i;
        
        // Build fixup entries for each fp16 cache
        for (auto& l : layers) {
            for (size_t idx : {l.k, l.v}) {
                FP16Fixup f;
                f.output_idx = state_to_output[idx];
                f.state_idx = idx;
                f.step_state_idx = l.step;
                const auto& sh = state_.init_shapes[idx];
                f.capacity = sh[1];
                f.per_pos = 1;
                for (size_t d = 2; d < sh.size(); ++d) f.per_pos *= sh[d];
                fp16_fixups_.push_back(f);
            }
        }
    }
    
    StateBufferIO& state() { return state_; }
    
    using Snapshot = StateBufferIO::Snapshot;
    using DiskSnapshot = StateBufferIO::DiskSnapshot;
    Snapshot take_snapshot() const { return state_.take_snapshot(compact_snapshots_); }
    void set_snapshot_compaction(bool enabled) { compact_snapshots_ = enabled; }
    void restore_snapshot(const Snapshot& snap) { state_.restore_snapshot(snap); }
    void restore_from_disk(const DiskSnapshot& ds) { state_.restore_from_disk(ds); }
    DiskSnapshot snapshot_to_disk(const Snapshot& snap) const { return state_.snapshot_to_disk(snap); }
    
    // Full re-initialization — creates fresh StateBufferIO from session metadata.
    // Required for models with dynamic states (e.g. main transformer KV cache)
    // where shapes change between runs.
    void reinit() {
        state_ = StateBufferIO();
        state_.init(sess_, delta_kv_outputs_ || single_buffer_large_f32_cache_);
        discover_delta_kv_states();
    }
    
    // Lightweight reset — zeroes existing buffers without reallocation.
    // Only safe for models with fixed-size states (e.g. Mimi decoder).
    void reset_state() {
        state_.reset();
    }
    
    std::vector<Ort::Value> run(const std::vector<Ort::Value>& non_state_inputs) {
        binding_->ClearBoundInputs();
        binding_->ClearBoundOutputs();
        
        const auto& in_names = sess_.input_names();
        const auto& out_names = sess_.output_names();
        
        size_t non_state_idx = 0;
        size_t state_idx = 0;
        for (size_t i = 0; i < in_names.size(); ++i) {
            if (in_names[i].find("state_") == 0) {
                binding_->BindInput(in_names[i].c_str(), state_.create_input_value(state_idx++, mem_));
            } else {
                binding_->BindInput(in_names[i].c_str(), non_state_inputs[non_state_idx++]);
            }
        }
        
        std::vector<std::pair<size_t, size_t>> dynamic_out_states;
        delta_out_states_.clear();
        state_idx = 0;
        for (size_t i = 0; i < out_names.size(); ++i) {
            if (out_names[i].find("out_state_") == 0) {
                if (state_idx < delta_kv_state_.size() && delta_kv_state_[state_idx]) {
                    binding_->BindOutput(out_names[i].c_str(), mem_);
                    delta_out_states_.push_back({i, state_idx});
                } else if (state_.is_dynamic[state_idx]) {
                    binding_->BindOutput(out_names[i].c_str(), mem_);
                    dynamic_out_states.push_back({i, state_idx});
                } else {
                    binding_->BindOutput(out_names[i].c_str(), state_.create_output_value(state_idx, mem_));
                }
                state_idx++;
            } else {
                binding_->BindOutput(out_names[i].c_str(), mem_);
            }
        }
        
        sess_.run_with_binding(*binding_);
        auto outputs = binding_->GetOutputValues();
        for (auto& [out_idx, st_idx] : dynamic_out_states) {
            state_.copy_from_output(st_idx, outputs[out_idx]);
        }
        for (auto& [out_idx, st_idx] : delta_out_states_) {
            const size_t step_idx = delta_step_state_[st_idx];
            const int64_t old_step = state_.i64[state_.in_buf()][step_idx][0];
            const int64_t new_step = state_.i64[state_.out_buf()][step_idx][0];
            if (state_.types[st_idx] == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT16)
                state_.copy_delta_f16(st_idx, old_step, new_step, outputs[out_idx]);
            else
                state_.copy_delta_f32(st_idx, old_step, new_step, outputs[out_idx]);
        }
        
        // FP16 fixup: if ORT ignored our pre-bound buffer for ScatterElements,
        // copy just the newly written positions from ORT's output to our buffer.
        // When ORT honored our buffer (src == dst), this loop is a no-op.
        for (const auto& f : fp16_fixups_) {
            auto* ort_ptr = reinterpret_cast<const uint16_t*>(
                outputs[f.output_idx].GetTensorData<Ort::Float16_t>());
            auto* our_ptr = state_.f16[0][f.state_idx].data();
            if (ort_ptr != our_ptr) {
                // ORT used internal buffer. Copy the written positions.
                // old_step is still in in_buf (pre-swap), new_step in out_buf.
                int64_t old_step = state_.i64[state_.in_buf()][f.step_state_idx][0];
                int64_t new_step = state_.i64[state_.out_buf()][f.step_state_idx][0];
                int64_t L = new_step - old_step;
                int64_t start = ((old_step % f.capacity) + f.capacity) % f.capacity;
                if (start + L <= f.capacity) {
                    std::memcpy(our_ptr + start * f.per_pos,
                                ort_ptr + start * f.per_pos,
                                L * f.per_pos * sizeof(uint16_t));
                } else {
                    int64_t first = f.capacity - start;
                    std::memcpy(our_ptr + start * f.per_pos,
                                ort_ptr + start * f.per_pos,
                                first * f.per_pos * sizeof(uint16_t));
                    std::memcpy(our_ptr, ort_ptr, (L - first) * f.per_pos * sizeof(uint16_t));
                }
            }
        }
        
        state_.swap();
        
        std::vector<Ort::Value> result;
        for (size_t i = 0; i < out_names.size(); ++i) {
            if (out_names[i].find("out_state_") != 0) {
                result.push_back(std::move(outputs[i]));
            }
        }
        return result;
    }
    
    Ort::MemoryInfo& mem() { return mem_; }
};

// ════════════════════════════════════════════════════════════════════════════
// Tokenizer
// ════════════════════════════════════════════════════════════════════════════

class Tokenizer {
    sentencepiece::SentencePieceProcessor proc_;
public:
    explicit Tokenizer(const std::string& path) {
        auto s = proc_.Load(path);
        if (!s.ok()) throw std::runtime_error("Failed to load tokenizer: " + s.ToString());
    }
    std::vector<int> encode(const std::string& text) const {
        std::vector<int> ids;
        proc_.Encode(text, &ids);
        return ids;
    }
};

// ════════════════════════════════════════════════════════════════════════════
// TTS Engine
// ════════════════════════════════════════════════════════════════════════════

class PocketTTS {
public:
    static constexpr int SR = 24000;
    
    explicit PocketTTS(const Config& cfg = {}) : cfg_(cfg) {
        rng::seed(uint64_t(std::chrono::high_resolution_clock::now().time_since_epoch().count()));
        tok_ = std::make_unique<Tokenizer>(cfg_.tokenizer_path);
        
        // Thread budget: --threads sets the total. During pipelined streaming,
        // the AR generator and Mimi decoder run simultaneously, so we split the
        // budget between them. Non-pipelined models (encoder, text conditioner)
        // get the full budget since they run alone.
        int cores = std::max(1, int(std::thread::hardware_concurrency()));
        int total = cfg_.num_threads ? cfg_.num_threads : std::max(2, cores / 2);
        // Balance threads so gen thread and decoder thread finish at roughly the same time.
        // AR is compute-dense per step; decoder has fewer but heavier calls.
        int threads_dec = std::max(1, total / 2);
        int threads_ar = std::max(1, total - threads_dec);
        int threads_full = total;
        
        auto make_opts = [](int threads) {
            Ort::SessionOptions opts;
            opts.SetIntraOpNumThreads(threads);
            opts.SetInterOpNumThreads(1);
            opts.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_ALL);
            return opts;
        };
        
        // Arena disabled for sessions with large or variable-size inputs that
        // run infrequently — ORT's arena never releases memory back to the OS,
        // so a single large allocation permanently inflates RSS.
        //   - mimi_encoder: processes up to 720k float samples on cache miss
        //   - mimi_decoder: reset per sentence during streaming
        auto make_opts_no_arena = [](int threads) {
            Ort::SessionOptions opts;
            opts.SetIntraOpNumThreads(threads);
            opts.SetInterOpNumThreads(1);
            opts.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_ALL);
            opts.DisableMemPattern();
            opts.DisableCpuMemArena();
            return opts;
        };
        
        auto opts_full = make_opts(threads_full);
        auto opts_ar = make_opts(threads_ar);
        auto opts_enc = make_opts_no_arena(threads_full);
        auto opts_dec = make_opts_no_arena(threads_dec);
        register_custom_attention_ops(opts_ar);
        register_custom_attention_ops(opts_dec);
        
        if (cfg_.verbose) {
            std::cout << "\n========== ONNX RUNTIME INFO ==========\n";
            std::cout << "  ORT Version: " << OrtGetApiBase()->GetVersionString() << "\n";
            std::cout << "  Thread budget: " << total << " (AR: " << threads_ar 
                      << ", decoder: " << threads_dec << ", full: " << threads_full << ")\n";
            auto providers = Ort::GetAvailableProviders();
            std::cout << "  Execution Providers: ";
            for (size_t i = 0; i < providers.size(); ++i) {
                if (i > 0) std::cout << ", ";
                std::cout << providers[i];
            }
            std::cout << "\n================================\n";
        }
        
        auto& env = get_ort_env();
        std::string sfx = cfg_.precision == "int8" ? "_int8" : "";
        std::string main_path = cfg_.models_dir + "/flow_lm_main" + sfx + ".onnx";
        bool main_delta_kv = false;
        bool main_custom_attention = false;
        if (cfg_.lsd_steps == 1) {
            const std::string fp16_custom_merged_path = cfg_.models_dir + "/flow_lm_main_delta_attn_flow_fp16kv" + sfx + ".onnx";
            if (kCustomAttentionAvailable && fp16_cache_attention_fast() && file_exists(fp16_custom_merged_path)) {
                main_path = fp16_custom_merged_path;
                main_delta_kv = true;
                main_custom_attention = true;
                merged_flow_ = true;
            }
            const std::string custom_merged_path = cfg_.models_dir + "/flow_lm_main_delta_attn_flow" + sfx + ".onnx";
            if (!main_delta_kv && kCustomAttentionAvailable && file_exists(custom_merged_path)) {
                main_path = custom_merged_path;
                main_delta_kv = true;
                main_custom_attention = true;
                merged_flow_ = true;
            }
            const std::string merged_path = cfg_.models_dir + "/flow_lm_main_delta_flow" + sfx + ".onnx";
            if (!main_delta_kv && file_exists(merged_path)) {
                main_path = merged_path;
                main_delta_kv = true;
                merged_flow_ = true;
            }
        }
        if (!main_delta_kv && kCustomAttentionAvailable) {
            const std::string custom_path = cfg_.models_dir + "/flow_lm_main_delta_attn" + sfx + ".onnx";
            if (file_exists(custom_path)) {
                main_path = custom_path;
                main_delta_kv = true;
                main_custom_attention = true;
            }
        }
        if (!main_delta_kv) {
            const std::string delta_path = cfg_.models_dir + "/flow_lm_main_delta" + sfx + ".onnx";
            if (file_exists(delta_path)) {
                main_path = delta_path;
                main_delta_kv = true;
            }
        }
        std::string decoder_path = cfg_.models_dir + "/mimi_decoder" + sfx + ".onnx";
        bool decoder_delta_kv = false;
        bool decoder_custom_attention = false;
        const std::string custom_decoder_path = cfg_.models_dir + "/mimi_decoder_delta_attn" + sfx + ".onnx";
        if (kCustomAttentionAvailable && file_exists(custom_decoder_path)) {
            decoder_path = custom_decoder_path;
            decoder_delta_kv = true;
            decoder_custom_attention = true;
        }
        const std::string delta_decoder_path = cfg_.models_dir + "/mimi_decoder_delta" + sfx + ".onnx";
        if (!decoder_delta_kv && file_exists(delta_decoder_path)) {
            decoder_path = delta_decoder_path;
            decoder_delta_kv = true;
        }
        
        enc_ = std::make_unique<OrtSession>(env, cfg_.models_dir + "/mimi_encoder.onnx", opts_enc, "mimi_encoder");
        txt_ = std::make_unique<OrtSession>(env, cfg_.models_dir + "/text_conditioner.onnx", opts_full, "text_conditioner");
        main_ = std::make_unique<OrtSession>(env, main_path, opts_ar,
            merged_flow_ ? (main_custom_attention ? "flow_lm_main_delta_attn_flow" + sfx : "flow_lm_main_delta_flow" + sfx) :
            (main_custom_attention ? "flow_lm_main_delta_attn" + sfx :
            (main_delta_kv ? "flow_lm_main_delta" + sfx : "flow_lm_main" + sfx)));
        if (!merged_flow_)
            flow_ = std::make_unique<OrtSession>(env, cfg_.models_dir + "/flow_lm_flow" + sfx + ".onnx", opts_ar, "flow_lm_flow" + sfx);
        dec_ = std::make_unique<OrtSession>(env, decoder_path, opts_dec,
            decoder_custom_attention ? "mimi_decoder_delta_attn" + sfx :
            (decoder_delta_kv ? "mimi_decoder_delta" + sfx : "mimi_decoder" + sfx));
        
        main_runner_ = std::make_unique<StatefulRunner>(*main_, main_delta_kv);
        dec_runner_ = std::make_unique<StatefulRunner>(*dec_, decoder_delta_kv, true);
        
        dt_ = 1.0f / cfg_.lsd_steps;
        st_values_.reserve(cfg_.lsd_steps);
        for (int j = 0; j < cfg_.lsd_steps; ++j) {
            float s = float(j) / cfg_.lsd_steps;
            st_values_.emplace_back(s, s + dt_);
        }
        
        if (cfg_.verbose) {
            std::cerr << "\n========== MODEL INFO ==========\n";
            main_->print_info();
            dec_->print_info();
            std::cerr << "================================\n";
        }
    }
    
    // ── Audio I/O ───────────────────────────────────────────────────────────
    
    static AudioData load_audio(const std::string& path) {
        auto _ = g_prof.time("load_audio");
        
        // Detect format from extension
        std::string ext;
        size_t dot = path.rfind('.');
        if (dot != std::string::npos) {
            ext = path.substr(dot);
            for (auto& c : ext) c = ascii_to_lower((unsigned char)c);
        }
        
        float* raw = nullptr;
        unsigned ch = 0, sr = 0;
        drwav_uint64 n = 0;
        
        if (ext == ".mp3") {
            drmp3_config mp3_cfg{};
            drmp3_uint64 mp3_n = 0;
            raw = drmp3_open_file_and_read_pcm_frames_f32(path.c_str(), &mp3_cfg, &mp3_n, nullptr);
            ch = mp3_cfg.channels;
            sr = mp3_cfg.sampleRate;
            n = mp3_n;
        } else if (ext == ".flac" || ext == ".ogg") {
            drflac_uint64 flac_n = 0;
            raw = drflac_open_file_and_read_pcm_frames_f32(path.c_str(), &ch, &sr, &flac_n, nullptr);
            n = flac_n;
        } else {
            // Default to WAV (handles .wav and any unknown extension)
            raw = drwav_open_file_and_read_pcm_frames_f32(path.c_str(), &ch, &sr, &n, nullptr);
        }
        
        if (!raw) throw std::runtime_error("Failed to load audio: " + path);
        
        std::vector<float> mono(n);
        for (size_t i = 0; i < n; ++i) {
            float sum = 0;
            for (unsigned c = 0; c < ch; ++c) sum += raw[i * ch + c];
            mono[i] = sum / ch;
        }
        
        if (ext == ".mp3") drmp3_free(raw, nullptr);
        else if (ext == ".flac" || ext == ".ogg") drflac_free(raw, nullptr);
        else drwav_free(raw, nullptr);
        
        if (sr != SR) {
            auto _ = g_prof.time("resample");
            mono = resample(mono, sr, SR);
        }
        
        float mx = *std::max_element(mono.begin(), mono.end(), [](float a, float b) { return std::abs(a) < std::abs(b); });
        if (std::abs(mx) > 1) for (auto& s : mono) s /= std::abs(mx);
        
        return {std::move(mono), SR};
    }
    
    static void save_audio(const AudioData& a, const std::string& path) {
        auto _ = g_prof.time("save_audio");
        drwav w;
        drwav_data_format fmt{drwav_container_riff, DR_WAVE_FORMAT_IEEE_FLOAT, 1, drwav_uint32(a.sample_rate), 32};
        if (!drwav_init_file_write(&w, path.c_str(), &fmt, nullptr))
            throw std::runtime_error("Failed to write: " + path);
        drwav_write_pcm_frames(&w, a.samples.size(), a.samples.data());
        drwav_uninit(&w);
    }
    
    // ── Voice Encoding ──────────────────────────────────────────────────────
    
    Tensor encode_voice(const std::string& path, bool use_cache = true) {
        auto timer = g_prof.time("encode_voice");
        
        if (use_cache && cfg_.voice_cache) {
            std::string cache_path = cache::get_cache_path(cfg_.voices_dir, path);
            
            if (cache::is_cache_valid(path, cache_path)) {
                auto cache_timer = g_prof.time("encode_voice.cache_load");
                std::vector<int64_t> shape;
                std::vector<float> data;
                if (cache::load_embedding(cache_path, shape, data)) {
                    if (cfg_.verbose) {
                        std::cerr << "  Loaded cached embedding: " << cache_path << "\n";
                    }
                    return Tensor(std::move(data), std::move(shape));
                }
            }
        }
        
        auto a = load_audio(path);
        
        // Truncate to 30 seconds max — matches Python, prevents OOM on long samples
        static constexpr size_t MAX_VOICE_SAMPLES = 30 * SR;  // 720000 at 24kHz
        if (a.samples.size() > MAX_VOICE_SAMPLES) {
            a.samples.resize(MAX_VOICE_SAMPLES);
            if (cfg_.verbose) std::cerr << "  Voice truncated to 30s\n";
        }
        
        Tensor t({1, 1, int64_t(a.samples.size())});
        std::copy(a.samples.begin(), a.samples.end(), t.data.begin());
        
        Ort::MemoryInfo m = Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault);
        std::vector<Ort::Value> in;
        in.push_back(Ort::Value::CreateTensor<float>(m, t.ptr(), t.numel(), t.shape.data(), t.shape.size()));
        
        auto out = enc_->run(in);
        auto sh = out[0].GetTensorTypeAndShapeInfo().GetShape();
        size_t n = 1;
        for (auto d : sh) n *= d;
        
        Tensor r(std::vector<float>(out[0].GetTensorData<float>(), out[0].GetTensorData<float>() + n),
                 std::vector<int64_t>(sh.begin(), sh.end()));
        
        while (r.shape.size() > 3) r = r.squeeze(0);
        if (r.shape.size() < 3) r.reshape({1, r.shape[0], r.shape[1]});
        
        if (use_cache && cfg_.voice_cache) {
            std::string cache_path = cache::get_cache_path(cfg_.voices_dir, path);
            if (cache::save_embedding(cache_path, r.shape, r.data)) {
                if (cfg_.verbose) {
                    std::cerr << "  Saved embedding cache: " << cache_path << "\n";
                }
            }
        }
        
        return r;
    }
    
    // ── Public API ──────────────────────────────────────────────────────────
    
    AudioData generate(const std::string& text, const std::string& voice, int max_frames = 500) {
        voice_kv_cache_path_.clear();
        return generate(text, get_voice(voice), max_frames, true);
    }
    
    AudioData generate(const std::string& text, const Tensor& voice, int max_frames = 500,
                       bool preserve_voice_path = false);
    void stream(const std::string& text, const std::string& voice, StreamCallback cb,
                int max_frames = 500, CancelCheck cancel_check = {});
    void stream(const std::string& text, const Tensor& voice, StreamCallback cb,
                int max_frames = 500, CancelCheck cancel_check = {},
                bool preserve_voice_path = false, const std::string& cache_path = {});
    void set_text_options(bool pad_short, int short_eos, int long_eos) {
        if (short_eos < 0 || short_eos > 10 || long_eos < 0 || long_eos > 10)
            throw std::invalid_argument("Invalid Pocket text options");
        cfg_.pad_short_text = pad_short;
        cfg_.short_text_eos_frames = short_eos;
        cfg_.long_text_eos_frames = long_eos;
    }
    void set_verbatim_text(bool enabled) { cfg_.verbatim_text = enabled; }
    void set_eos_startup_frames(int frames) {
        if (frames < 0 || frames > 6)
            throw std::invalid_argument("Invalid Pocket EOS startup frames");
        cfg_.min_frames_before_eos = frames;
    }
    const std::string& last_stream_trace() const { return last_stream_trace_; }
    void set_snapshot_compaction(bool enabled) {
        if (!voice_kv_cache_.empty())
            throw std::logic_error("Set snapshot layout before preparing or generating voices");
        main_runner_->set_snapshot_compaction(enabled);
    }
    void set_generation_options(float temperature, int lsd_steps, float eos_threshold, int eos_extra_frames,
                                int first_chunk_frames, int max_chunk_frames,
                                bool append_terminal_punctuation) {
        cfg_.temperature = temperature;
        cfg_.lsd_steps = std::max(1, lsd_steps);
        cfg_.eos_threshold = eos_threshold;
        cfg_.eos_extra_frames = eos_extra_frames;
        cfg_.first_chunk_frames = std::max(1, first_chunk_frames);
        cfg_.max_chunk_frames = std::max(1, max_chunk_frames);
        cfg_.append_terminal_punctuation = append_terminal_punctuation;
        dt_ = 1.0f / cfg_.lsd_steps;
        st_values_.clear();
        st_values_.reserve(cfg_.lsd_steps);
        for (int j = 0; j < cfg_.lsd_steps; ++j) {
            float s = float(j) / cfg_.lsd_steps;
            st_values_.emplace_back(s, s + dt_);
        }
    }
    bool prepare_voice_cache(const Tensor& voice, const std::string& cache_path) {
        voice_kv_path_.clear();
        voice_kv_cache_path_ = cache_path;
        TensorI64 tokens = tokenize("Cache preparation.");
        auto prepared = make_gen(voice, tokens, 1, 0);
        (void)prepared;
        return cache::get_mtime(cache_path) > 0;
    }
    const Config& config() const { return cfg_; }
    
    double warmup() {
        auto start = std::chrono::high_resolution_clock::now();
        Tensor dummy_voice({1, 8, 1024});
        std::fill(dummy_voice.data.begin(), dummy_voice.data.end(), 0.0f);
        stream("Hi.", dummy_voice, [](const float*, size_t) { return true; }, 1);
        auto end = std::chrono::high_resolution_clock::now();
        return std::chrono::duration<double, std::milli>(end - start).count();
    }
    
    void print_profiling_report() const { g_prof.report(); }
    void reset_profiling() { g_prof.reset(); }

private:
    Config cfg_;
    std::string last_stream_trace_ = "[]";  // Read only after stream worker joins.
    std::unique_ptr<OrtSession> enc_, txt_, main_, flow_, dec_;
    std::unique_ptr<Tokenizer> tok_;
    std::unique_ptr<StatefulRunner> main_runner_;
    std::unique_ptr<StatefulRunner> dec_runner_;  // reused across stream() calls
    bool merged_flow_ = false;
    std::vector<std::pair<float, float>> st_values_;
    float dt_;
    std::unordered_map<std::string, Tensor> vcache_;
    
    // ── Voice Resolution ────────────────────────────────────────────────────
    
    std::string resolve_voice_path(const std::string& p) const {
        if (!p.empty() && p[0] == '/') return p;
        return cfg_.voices_dir + "/" + p;
    }
    
    const Tensor& get_voice(const std::string& p) {
        voice_kv_path_ = p;
        auto it = vcache_.find(p);
        if (it != vcache_.end()) return it->second;
        
        std::string resolved = resolve_voice_path(p);
        return vcache_[p] = encode_voice(resolved);
    }
    
    // ── Tokenization ────────────────────────────────────────────────────────
    
    TensorI64 tokenize(const std::string& text) {
        auto _ = g_prof.time("tokenize");
        std::string t = prepare_tokenizer_input(text, cfg_.verbatim_text);
        
        auto ids = tok_->encode(t);
        if (cfg_.verbose) std::cerr << "  Tokens: " << ids.size() << " from " << t.size() << " chars\n";
        TensorI64 r({1, int64_t(ids.size())});
        for (size_t i = 0; i < ids.size(); ++i) r.data[i] = ids[i];
        return r;
    }

    std::vector<std::string> split_for_token_limit(const std::string& text,
                                                    size_t max_tokens = 50) {
        auto pending = split_sentences(text);
        if (pending.empty()) pending.push_back(text);

        std::vector<std::string> result;
        for (std::string remaining : pending) {
            while (!remaining.empty()) {
                size_t start = remaining.find_first_not_of(" \t\n\r");
                if (start == std::string::npos) break;
                remaining.erase(0, start);

                auto [prepared, ignored_eos] = prepare_text(
                    remaining, cfg_.eos_extra_frames, cfg_.append_terminal_punctuation,
                    cfg_.pad_short_text, cfg_.short_text_eos_frames, cfg_.long_text_eos_frames, cfg_.verbatim_text);
                (void)ignored_eos;
                if (prepared.empty() || tok_->encode(prepared).size() <= max_tokens) {
                    result.push_back(remaining);
                    break;
                }

                // Pocket's Python runtime limits each model request to 50
                // SentencePiece tokens and prefers punctuation boundaries.
                // The C++ runtime formerly split only at sentence endings, so
                // comma-separated lists could reach nearly twice that limit
                // and cause repetitions, omissions, or runaway generation.
                size_t punctuation_cut = std::string::npos;
                size_t whitespace_cut = std::string::npos;
                for (size_t i = 1; i < remaining.size(); ++i) {
                    if (!ascii_is_space((unsigned char)remaining[i])) continue;
                    std::string candidate = remaining.substr(0, i);
                    auto [candidate_prepared, candidate_eos] =
                        prepare_text(candidate, cfg_.eos_extra_frames, cfg_.append_terminal_punctuation,
                                cfg_.pad_short_text, cfg_.short_text_eos_frames, cfg_.long_text_eos_frames, cfg_.verbatim_text);
                    (void)candidate_eos;
                    if (tok_->encode(candidate_prepared).size() > max_tokens) break;
                    whitespace_cut = i;
                    char previous = remaining[i - 1];
                    if (previous == ',' || previous == ';' || previous == ':') {
                        punctuation_cut = i;
                    }
                }

                size_t cut = punctuation_cut != std::string::npos
                    ? punctuation_cut
                    : whitespace_cut;
                if (cut == std::string::npos) {
                    // Extremely long unbroken input is unusual for screen
                    // readers. Preserve UTF-8 byte boundaries while finding a
                    // final defensive split that fits the model.
                    cut = remaining.size();
                    while (cut > 1) {
                        --cut;
                        while (cut > 1 &&
                               ((unsigned char)remaining[cut] & 0xC0) == 0x80) {
                            --cut;
                        }
                        std::string candidate = remaining.substr(0, cut);
                        auto [candidate_prepared, candidate_eos] =
                            prepare_text(candidate, cfg_.eos_extra_frames, cfg_.append_terminal_punctuation,
                                cfg_.pad_short_text, cfg_.short_text_eos_frames, cfg_.long_text_eos_frames, cfg_.verbatim_text);
                        (void)candidate_eos;
                        if (tok_->encode(candidate_prepared).size() <= max_tokens) break;
                    }
                }

                result.push_back(remaining.substr(0, cut));
                remaining.erase(0, cut);
            }
        }
        return result;
    }
    
    // ── LatentGen ───────────────────────────────────────────────────────────
    // Autoregressive latent generator. Each call to next() runs the main
    // transformer for one frame, then solves the flow matching ODE to produce
    // a 32-dim latent vector for the Mimi decoder.
    //
    // Construction has two paths:
    //   - Full: runs voice conditioning + text conditioning from scratch
    //   - Cached: restores a KV snapshot then runs text conditioning only
    
    class LatentGen {
        PocketTTS& tts;
        int max_, idx_ = 0, extra_ = 0;
        int eos_frame_ = -1;
        int first_crossing_ = -1, suppressed_ = 0, steps_ = 0;
        std::vector<float> startup_scores_;
        int eos_extra_;  // frames to generate after EOS
        bool done_ = false, eos_ = false;
        float temp_;
        Ort::MemoryInfo m_;
        
        StatefulRunner& main_runner_;
        
        std::vector<float> fx_, cl_, cond_, temb_;
        std::vector<int64_t> csh_, tsh_;
        std::vector<Ort::Value> flow_inputs_;
        
        static constexpr int64_t curr_shape_[3] = {1, 1, 32};
        static constexpr int64_t empty_text_shape_[3] = {1, 0, 1024};
        static constexpr int64_t empty_seq_shape_[3] = {1, 0, 32};
        static constexpr int64_t s_shape_[2] = {1, 1};
        static constexpr int64_t x_shape_[2] = {1, 32};
        
        std::vector<float> s_buf_{1}, t_buf_{1};
        std::vector<float> zero_x_ = std::vector<float>(32, 0.0f);
        
        void cond_pass(const float* d, size_t sz, const std::vector<int64_t>& sh) {
            std::vector<Ort::Value> inputs;
            inputs.push_back(Ort::Value::CreateTensor<float>(m_, nullptr, 0, empty_seq_shape_, 3));
            inputs.push_back(Ort::Value::CreateTensor<float>(m_, const_cast<float*>(d), sz, sh.data(), sh.size()));
            if (tts.merged_flow_)
                inputs.push_back(Ort::Value::CreateTensor<float>(m_, zero_x_.data(), 32, x_shape_, 2));
            main_runner_.run(inputs);
        }
        
    public:
        using Snapshot = StatefulRunner::Snapshot;
        
        // Full path: voice conditioning → (optional snapshot) → text conditioning
        LatentGen(PocketTTS& t, const Tensor& v, const TensorI64& tid, int max, int eos_extra, Snapshot* out_voice_snap = nullptr)
            : tts(t), max_(max), eos_extra_(eos_extra), m_(Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault)),
              fx_(32, 0), cl_(32, std::numeric_limits<float>::quiet_NaN()),
              main_runner_(*tts.main_runner_) {
            temp_ = std::sqrt(tts.cfg_.temperature);
            flow_inputs_.reserve(4);
            
            main_runner_.reinit();
            
            {
                auto _ = g_prof.time("text_conditioning");
                std::vector<Ort::Value> in;
                in.push_back(Ort::Value::CreateTensor<int64_t>(m_, const_cast<int64_t*>(tid.ptr()), tid.numel(), tid.shape.data(), tid.shape.size()));
                auto out = tts.txt_->run(in);
                
                auto sh = out[0].GetTensorTypeAndShapeInfo().GetShape();
                size_t n = 1;
                for (auto d : sh) n *= d;
                temb_.assign(out[0].GetTensorData<float>(), out[0].GetTensorData<float>() + n);
                tsh_.assign(sh.begin(), sh.end());
                if (tsh_.size() == 2) tsh_.insert(tsh_.begin(), 1);
            }
            
            {
                auto _ = g_prof.time("voice_conditioning_pass");
                cond_pass(v.ptr(), v.numel(), v.shape);
            }
            
            if (out_voice_snap) *out_voice_snap = main_runner_.take_snapshot();
            
            {
                auto _ = g_prof.time("text_conditioning_pass");
                cond_pass(temb_.data(), temb_.size(), tsh_);
            }
        }
        
        // Cached path: restore KV snapshot → text conditioning only
        LatentGen(PocketTTS& t, const Snapshot& voice_snap, const TensorI64& tid, int max, int eos_extra)
            : tts(t), max_(max), eos_extra_(eos_extra), m_(Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault)),
              fx_(32, 0), cl_(32, std::numeric_limits<float>::quiet_NaN()),
              main_runner_(*tts.main_runner_) {
            temp_ = std::sqrt(tts.cfg_.temperature);
            flow_inputs_.reserve(4);
            
            {
                auto _ = g_prof.time("text_conditioning");
                std::vector<Ort::Value> in;
                in.push_back(Ort::Value::CreateTensor<int64_t>(m_, const_cast<int64_t*>(tid.ptr()), tid.numel(), tid.shape.data(), tid.shape.size()));
                auto out = tts.txt_->run(in);
                
                auto sh = out[0].GetTensorTypeAndShapeInfo().GetShape();
                size_t n = 1;
                for (auto d : sh) n *= d;
                temb_.assign(out[0].GetTensorData<float>(), out[0].GetTensorData<float>() + n);
                tsh_.assign(sh.begin(), sh.end());
                if (tsh_.size() == 2) tsh_.insert(tsh_.begin(), 1);
            }
            
            {
                auto _ = g_prof.time("voice_kv_restore");
                main_runner_.restore_snapshot(voice_snap);
            }
            
            {
                auto _ = g_prof.time("text_conditioning_pass");
                cond_pass(temb_.data(), temb_.size(), tsh_);
            }
        }
        
        bool has_next() const { return !done_ && idx_ < max_; }
        
        Tensor next() {
            if (!has_next()) throw std::runtime_error("No more latents");
            
            float eos_logit = 0;
            
            if (tts.merged_flow_) {
                auto _ = g_prof.time("frame:rng");
                if (temp_ > 0) {
                    rng::fill_normal(fx_.data(), 32, 0, temp_);
                    float nc = tts.cfg_.noise_clamp;
                    if (nc > 0) for (auto& v : fx_) v = std::max(-nc, std::min(nc, v));
                } else std::fill(fx_.begin(), fx_.end(), 0.0f);
            }

            std::vector<Ort::Value> main_outputs;
            {
                auto _ = g_prof.time("frame:main_model");
                std::vector<Ort::Value> inputs;
                inputs.push_back(Ort::Value::CreateTensor<float>(m_, cl_.data(), cl_.size(), curr_shape_, 3));
                inputs.push_back(Ort::Value::CreateTensor<float>(m_, nullptr, 0, empty_text_shape_, 3));
                if (tts.merged_flow_)
                    inputs.push_back(Ort::Value::CreateTensor<float>(m_, fx_.data(), 32, x_shape_, 2));
                
                main_outputs = main_runner_.run(inputs);
                
                auto csh = main_outputs[0].GetTensorTypeAndShapeInfo().GetShape();
                size_t cn = 1;
                for (auto d : csh) cn *= d;
                cond_.assign(main_outputs[0].GetTensorData<float>(), main_outputs[0].GetTensorData<float>() + cn);
                csh_.assign(csh.begin(), csh.end());
                
                eos_logit = main_outputs[1].GetTensorData<float>()[0];
            }
            
            ++steps_;
            if (startup_scores_.size() < 8) startup_scores_.push_back(eos_logit);
            if (eos_logit > tts.cfg_.eos_threshold) {
                if (first_crossing_ < 0) first_crossing_ = idx_;
                if (idx_ < tts.cfg_.min_frames_before_eos) ++suppressed_;
            }
            if (!eos_ && accepts_eos(eos_logit, tts.cfg_.eos_threshold,
                                      idx_, tts.cfg_.min_frames_before_eos)) {
                eos_ = true;
                eos_frame_ = idx_;
            }
            
            if (eos_) {
                if (++extra_ > eos_extra_) { 
                    done_ = true; 
                    return Tensor(); 
                }
            }
            
            if (tts.merged_flow_) {
                const float* latent = main_outputs[2].GetTensorData<float>();
                std::copy(latent, latent + 32, fx_.begin());
            } else {
            {
                auto _ = g_prof.time("frame:rng");
                if (temp_ > 0) {
                    rng::fill_normal(fx_.data(), 32, 0, temp_);
                    float nc = tts.cfg_.noise_clamp;
                    if (nc > 0) for (auto& v : fx_) v = std::max(-nc, std::min(nc, v));
                }
                else std::fill(fx_.begin(), fx_.end(), 0.0f);
            }
            
            {
                auto _ = g_prof.time("frame:flow_steps");
                for (const auto& [s, t] : tts.st_values_) {
                    s_buf_[0] = s;
                    t_buf_[0] = t;
                    
                    flow_inputs_.clear();
                    flow_inputs_.push_back(Ort::Value::CreateTensor<float>(m_, cond_.data(), cond_.size(), csh_.data(), csh_.size()));
                    flow_inputs_.push_back(Ort::Value::CreateTensor<float>(m_, s_buf_.data(), 1, s_shape_, 2));
                    flow_inputs_.push_back(Ort::Value::CreateTensor<float>(m_, t_buf_.data(), 1, s_shape_, 2));
                    flow_inputs_.push_back(Ort::Value::CreateTensor<float>(m_, fx_.data(), 32, x_shape_, 2));
                    
                    auto fo = tts.flow_->run(flow_inputs_);
                    const float* out_data = fo[0].GetTensorData<float>();
                    
                    for (int i = 0; i < 32; ++i)
                        fx_[i] += out_data[i] * tts.dt_;
                }
            }
            }
            
            std::copy(fx_.begin(), fx_.end(), cl_.begin());
            idx_++;
            return Tensor({fx_.begin(), fx_.end()}, {1, 1, 32});
        }
        
        int frame_idx() const { return idx_; }
        int eos_frame() const { return eos_frame_; }
        bool ended_by_eos() const { return done_; }
        std::string trace() const {
            std::ostringstream out;
            out << "\"minimum\":" << tts.cfg_.min_frames_before_eos
                << ",\"threshold\":" << tts.cfg_.eos_threshold
                << ",\"firstCrossing\":" << first_crossing_
                << ",\"firstEOS\":" << eos_frame_
                << ",\"suppressedCrossings\":" << suppressed_
                << ",\"modelSteps\":" << steps_
                << ",\"generatedFrames\":" << idx_
                << ",\"maximumFrames\":" << max_
                << ",\"extraFrames\":" << eos_extra_
                << ",\"startupScores\":[";
            for (size_t i = 0; i < startup_scores_.size(); ++i) {
                if (i) out << ',';
                if (std::isfinite(startup_scores_[i])) out << startup_scores_[i];
                else out << "null";
            }
            out << ']';
            return out.str();
        }
    };
    
    friend class LatentGen;
    
    // ── Voice KV Cache ──────────────────────────────────────────────────────
    // Three-tier cache for voice-conditioned KV state:
    //   1. In-memory snapshot (fastest, ~1ms restore)
    //   2. On-disk .kv file (fast, ~4ms restore)
    //   3. Full recomputation (slow, hundreds of ms)
    
    using VoiceKVSnapshot = LatentGen::Snapshot;
    
    struct VoiceKVCacheEntry {
        uint64_t hash;
        VoiceKVSnapshot snapshot;
        uint64_t last_use;
    };

    // Event-oriented screen-reader clients frequently alternate between a
    // small number of speakers. Keeping only the most recent conditioned KV
    // state makes every alternation pay the full voice-conditioning cost.
    // Four entries cover focus, role/state, and two auxiliary voices while
    // keeping the additional memory bounded.
    static constexpr size_t voice_kv_cache_limit_ = 4;
    std::vector<VoiceKVCacheEntry> voice_kv_cache_;
    uint64_t voice_kv_use_counter_ = 0;
    std::string voice_kv_path_;
    std::string voice_kv_cache_path_;

    bool persist_voice_snapshot(const std::string& path, const VoiceKVSnapshot& snapshot) {
        if (path.empty()) return false;
        auto ds = main_runner_->snapshot_to_disk(snapshot);
        return ds.save_to_disk_atomic(path);
    }

    VoiceKVSnapshot* find_voice_kv_snapshot(uint64_t hash) {
        for (auto& entry : voice_kv_cache_) {
            if (entry.hash == hash) {
                entry.last_use = ++voice_kv_use_counter_;
                return &entry.snapshot;
            }
        }
        return nullptr;
    }

    VoiceKVSnapshot& cache_voice_kv_snapshot(uint64_t hash, VoiceKVSnapshot snapshot) {
        if (voice_kv_cache_.size() >= voice_kv_cache_limit_) {
            auto oldest = std::min_element(
                voice_kv_cache_.begin(), voice_kv_cache_.end(),
                [](const VoiceKVCacheEntry& a, const VoiceKVCacheEntry& b) {
                    return a.last_use < b.last_use;
                });
            *oldest = VoiceKVCacheEntry{hash, std::move(snapshot), ++voice_kv_use_counter_};
            return oldest->snapshot;
        }
        voice_kv_cache_.push_back(
            VoiceKVCacheEntry{hash, std::move(snapshot), ++voice_kv_use_counter_});
        return voice_kv_cache_.back().snapshot;
    }
    
    static uint64_t voice_hash(const Tensor& v) {
        uint64_t h = 14695981039346656037ull;
        // April 2026 embeddings begin with a shared BOS frame. Hashing only
        // the first few values therefore made every Sonata voice look
        // identical and incorrectly reused the first speaker's KV snapshot.
        // Include the shape and complete embedding so the cache follows the
        // actual speaker bank.
        for (int64_t dimension : v.shape) {
            uint64_t bits = static_cast<uint64_t>(dimension);
            h ^= bits;
            h *= 1099511628211ull;
        }
        for (size_t i = 0; i < v.data.size(); ++i) {
            uint32_t bits;
            memcpy(&bits, &v.data[i], sizeof(bits));
            h ^= bits;
            h *= 1099511628211ull;
        }
        return h;
    }
    
    LatentGen make_gen(const Tensor& v, const TensorI64& t, int max, int eos_extra) {
        uint64_t vh = voice_hash(v);
        
        // Tier 1: in-memory cache hit
        if (auto* cached = find_voice_kv_snapshot(vh)) {
            if (!voice_kv_cache_path_.empty() && cache::get_mtime(voice_kv_cache_path_) == 0) {
                persist_voice_snapshot(voice_kv_cache_path_, *cached);
            }
            return LatentGen(*this, *cached, t, max, eos_extra);
        }

        // A Sonata NumPy bank supplies a content-addressed cache path. The
        // caller binds that path to the complete embedding and model identity,
        // so a cache file can be restored without treating a recording as a
        // speaker or relying on filename/mtime identity.
        if (!voice_kv_cache_path_.empty()) {
            StateBufferIO::DiskSnapshot ds;
            if (ds.load_from_disk(voice_kv_cache_path_)) {
                if (cfg_.verbose) std::cerr << "  Loaded explicit KV cache: " << voice_kv_cache_path_ << "\n";
                main_runner_->restore_from_disk(ds);
                auto& cached = cache_voice_kv_snapshot(vh, main_runner_->take_snapshot());
                return LatentGen(*this, cached, t, max, eos_extra);
            }
        }
        
        // Tier 2: disk cache hit
        if (cfg_.voice_cache && !voice_kv_path_.empty()) {
            std::string kv_path = cache::get_cache_path(cfg_.voices_dir, voice_kv_path_, "kv");
            std::string resolved = resolve_voice_path(voice_kv_path_);
            StateBufferIO::DiskSnapshot ds;
            if (cache::is_cache_valid(resolved, kv_path) && ds.load_from_disk(kv_path)) {
                if (cfg_.verbose) std::cerr << "  Loaded KV cache: " << kv_path << "\n";
                main_runner_->restore_from_disk(ds);
                auto& cached = cache_voice_kv_snapshot(vh, main_runner_->take_snapshot());
                return LatentGen(*this, cached, t, max, eos_extra);
            }
        }
        
        // Tier 3: full voice conditioning
        VoiceKVSnapshot snap;
        auto gen = LatentGen(*this, v, t, max, eos_extra, &snap);
        auto& cached = cache_voice_kv_snapshot(vh, std::move(snap));

        if (!voice_kv_cache_path_.empty()) {
            if (persist_voice_snapshot(voice_kv_cache_path_, cached) && cfg_.verbose) {
                std::cerr << "  Saved explicit KV cache: " << voice_kv_cache_path_ << "\n";
            }
        }
        
        if (cfg_.voice_cache && !voice_kv_path_.empty()) {
            std::string kv_path = cache::get_cache_path(cfg_.voices_dir, voice_kv_path_, "kv");
            auto ds = main_runner_->snapshot_to_disk(cached);
            if (ds.save_to_disk(kv_path)) {
                if (cfg_.verbose) std::cerr << "  Saved KV cache: " << kv_path << "\n";
            }
        }
        
        return gen;
    }
};

// Required for C++17 ODR-use of constexpr static members
constexpr int64_t PocketTTS::LatentGen::curr_shape_[3];
constexpr int64_t PocketTTS::LatentGen::empty_text_shape_[3];
constexpr int64_t PocketTTS::LatentGen::empty_seq_shape_[3];
constexpr int64_t PocketTTS::LatentGen::s_shape_[2];
constexpr int64_t PocketTTS::LatentGen::x_shape_[2];

// ── Out-of-line method definitions ──────────────────────────────────────────

AudioData PocketTTS::generate(const std::string& text, const Tensor& voice, int max_frames,
                              bool preserve_voice_path) {
    auto _ = g_prof.time("generate_total");
    
    auto sentences = split_sentences(text);
    if (sentences.empty()) sentences.push_back(text);
    
    if (sentences.size() == 1) {
        std::vector<float> samples;
        samples.reserve(max_frames * 2000);
        stream(sentences[0], voice, [&](const float* s, size_t n) {
            samples.insert(samples.end(), s, s + n);
            return true;
        }, max_frames, {}, preserve_voice_path);
        return {std::move(samples), SR};
    }
    
    // Multi-sentence: generate each independently, crossfade at boundaries
    static constexpr int XFADE_SAMPLES = 240;  // 10ms at 24kHz
    
    std::vector<float> all_samples;
    
    for (size_t i = 0; i < sentences.size(); ++i) {
        if (cfg_.verbose) {
            std::cerr << "  Sentence " << (i + 1) << "/" << sentences.size() 
                      << ": \"" << sentences[i].substr(0, 60) 
                      << (sentences[i].size() > 60 ? "..." : "") << "\"\n";
        }
        
        std::vector<float> chunk_samples;
        stream(sentences[i], voice, [&](const float* s, size_t n) {
            chunk_samples.insert(chunk_samples.end(), s, s + n);
            return true;
        }, max_frames, {}, preserve_voice_path);
        
        if (chunk_samples.empty()) continue;
        
        if (i > 0 && !all_samples.empty()) {
            int xfade = std::min(XFADE_SAMPLES, std::min(int(all_samples.size()), int(chunk_samples.size())));
            size_t tail_start = all_samples.size() - xfade;
            for (int j = 0; j < xfade; ++j) {
                float t = float(j) / float(xfade);
                all_samples[tail_start + j] = all_samples[tail_start + j] * (1.0f - t) + chunk_samples[j] * t;
            }
            all_samples.insert(all_samples.end(), chunk_samples.begin() + xfade, chunk_samples.end());
        } else {
            all_samples.insert(all_samples.end(), chunk_samples.begin(), chunk_samples.end());
        }
    }
    
    return {std::move(all_samples), SR};
}

void PocketTTS::stream(const std::string& text, const std::string& voice, StreamCallback cb,
                       int max_frames, CancelCheck cancel_check) {
    voice_kv_cache_path_.clear();
    stream(text, get_voice(voice), cb, max_frames, std::move(cancel_check), true);
}

void PocketTTS::stream(const std::string& text, const Tensor& voice, StreamCallback cb,
                       int max_frames, CancelCheck cancel_check, bool preserve_voice_path,
                       const std::string& cache_path) {
    // A caller-supplied embedding has no corresponding source WAV.  Never let
    // it inherit the disk-cache identity left by an earlier WAV-backed voice,
    // or a cache miss can restore that previous speaker's KV state and then
    // store it under the new embedding's hash.
    if (!preserve_voice_path) voice_kv_path_.clear();
    voice_kv_cache_path_ = cache_path;
    auto sentences = split_for_token_limit(text);
    last_stream_trace_ = "[";
    
    for (size_t si = 0; si < sentences.size(); ++si) {
        auto [prepared, eos_extra] = prepare_text(
            sentences[si], cfg_.eos_extra_frames, cfg_.append_terminal_punctuation,
            cfg_.pad_short_text, cfg_.short_text_eos_frames, cfg_.long_text_eos_frames, cfg_.verbatim_text);
        if (prepared.empty()) continue;
        auto tokens = tokenize(prepared);
        // Match Pocket TTS' native runaway guard: estimate at three text
        // tokens per second, add two seconds of slack, then convert to the
        // 12.5 Hz latent frame rate.  The caller's limit remains an absolute
        // ceiling, but short screen-reader utterances no longer run for the
        // fixed 40-second maximum when a model misses EOS.
        const int token_count = static_cast<int>(tokens.shape[1]);
        const int estimated_frames = static_cast<int>(
            std::ceil((static_cast<double>(token_count) / 3.0 + 2.0) * 12.5));
        const int effective_max_frames = std::min(max_frames, estimated_frames);
        auto gen = make_gen(voice, std::move(tokens), effective_max_frames, eos_extra);
        dec_runner_->reset_state();  // zero existing buffers, no reallocation
        
        // Pipelined: generator thread produces latent frames into a queue,
        // decoder (main thread) consumes them in chunks. The two ONNX sessions
        // (flow_lm_main and mimi_decoder) run on separate threads simultaneously.
        
        std::mutex mtx;
        std::condition_variable cv;
        std::deque<Tensor> queue;
        bool gen_done = false;
        bool aborted = false;
        
        std::thread gen_thread([&]() {
            while (gen.has_next()) {
                if (cancel_check && cancel_check()) break;
                {
                    std::lock_guard<std::mutex> lock(mtx);
                    if (aborted) break;
                }
                auto f = gen.next();
                if (cancel_check && cancel_check()) break;
                if (f.numel() == 0) break;
                {
                    std::lock_guard<std::mutex> lock(mtx);
                    if (aborted) break;
                    queue.push_back(std::move(f));
                }
                cv.notify_one();
            }
            {
                std::lock_guard<std::mutex> lock(mtx);
                gen_done = true;
            }
            cv.notify_one();
        });
        
        bool first = true;
        int decoded_frames = 0, decoder_calls = 0, first_decode_frames = 0;
        size_t decoded_samples = 0, handed_samples = 0;
        
        while (true) {
            if (cancel_check && cancel_check()) {
                std::lock_guard<std::mutex> lock(mtx);
                aborted = true;
                cv.notify_all();
                break;
            }
            int want = first ? cfg_.first_chunk_frames : cfg_.max_chunk_frames;
            
            std::vector<Tensor> batch;
            {
                std::unique_lock<std::mutex> lock(mtx);
                cv.wait(lock, [&]{
                    return (int)queue.size() >= want || gen_done || aborted
                        || (cancel_check && cancel_check());
                });
                if (cancel_check && cancel_check()) {
                    aborted = true;
                    break;
                }
                if (aborted) break;
                
                int take = gen_done ? (int)queue.size() : std::min((int)queue.size(), want);
                for (int i = 0; i < take; ++i) {
                    batch.push_back(std::move(queue.front()));
                    queue.pop_front();
                }
            }
            
            if (batch.empty() && gen_done) break;
            
            if (!batch.empty()) {
                auto lat = Tensor::concat(batch, 1);
                std::vector<Ort::Value> inputs;
                inputs.push_back(Ort::Value::CreateTensor<float>(dec_runner_->mem(), lat.ptr(), lat.numel(),
                                                                  lat.shape.data(), lat.shape.size()));
                
                auto outputs = dec_runner_->run(inputs);
                decoded_frames += static_cast<int>(batch.size());
                ++decoder_calls;
                if (decoder_calls == 1) first_decode_frames = static_cast<int>(batch.size());
                auto shape = outputs[0].GetTensorTypeAndShapeInfo().GetShape();
                size_t n = 1;
                for (auto d : shape) n *= d;
                decoded_samples += n;
                if (cancel_check && cancel_check()) {
                    std::lock_guard<std::mutex> lock(mtx);
                    aborted = true;
                    break;
                }
                if (!cb(outputs[0].GetTensorData<float>(), n)) {
                    std::lock_guard<std::mutex> lock(mtx);
                    aborted = true;
                    break;
                }
                handed_samples += n;
                first = false;
            }
        }
        
        if (gen_thread.joinable()) {
            gen_thread.join();
        }
        const bool cancelled = cancel_check && cancel_check();
        std::ostringstream trace;
        trace << (last_stream_trace_.size() > 1 ? ",{" : "{") << gen.trace()
              << ",\"decodedFrames\":" << decoded_frames
              << ",\"decoderCalls\":" << decoder_calls
              << ",\"firstDecodeFrames\":" << first_decode_frames
              << ",\"decodedSamples\":" << decoded_samples
              << ",\"handedSamples\":" << handed_samples
              << ",\"cancelled\":" << (cancelled ? "true" : "false")
              << ",\"termination\":\"" << (cancelled ? "cancel" : aborted ? "callback"
                    : gen.ended_by_eos() ? "eos" : "maximum") << "\"}";
        last_stream_trace_ += trace.str();
        if (aborted || cancelled) { last_stream_trace_ += ']'; return; }
    }
    last_stream_trace_ += ']';
}

// ════════════════════════════════════════════════════════════════════════════
// HTTP Server
// ════════════════════════════════════════════════════════════════════════════

static std::atomic<bool> g_server_running{true};
static ptt_socket_t g_server_fd = PTT_INVALID_SOCKET;

struct HttpRequest {
    std::string method;
    std::string path;
    std::string body;
    
    static HttpRequest parse(ptt_socket_t client_fd) {
        HttpRequest req;
        std::string data;
        char buf[4096];
        
        while (true) {
            ssize_t n = recv(client_fd, buf, (int)sizeof(buf), 0);
            if (n <= 0) break;
            data.append(buf, n);
            
            size_t header_end = data.find("\r\n\r\n");
            if (header_end != std::string::npos) {
                // Case-insensitive search for Content-Length header
                std::string lower_data = data.substr(0, header_end);
                for (auto& c : lower_data) c = ascii_to_lower((unsigned char)c);
                size_t cl_pos = lower_data.find("content-length:");
                
                if (cl_pos != std::string::npos) {
                    size_t cl_end = data.find("\r\n", cl_pos);
                    int content_length = std::stoi(data.substr(cl_pos + 15, cl_end - cl_pos - 15));
                    size_t body_start = header_end + 4;
                    
                    while (data.size() < body_start + content_length) {
                        n = recv(client_fd, buf, (int)sizeof(buf), 0);
                        if (n <= 0) break;
                        data.append(buf, n);
                    }
                }
                break;
            }
        }
        
        size_t line_end = data.find("\r\n");
        if (line_end != std::string::npos) {
            std::string line = data.substr(0, line_end);
            size_t sp1 = line.find(' ');
            size_t sp2 = line.find(' ', sp1 + 1);
            if (sp1 != std::string::npos && sp2 != std::string::npos) {
                req.method = line.substr(0, sp1);
                req.path = line.substr(sp1 + 1, sp2 - sp1 - 1);
            }
        }
        
        size_t body_start = data.find("\r\n\r\n");
        if (body_start != std::string::npos) {
            req.body = data.substr(body_start + 4);
        }
        
        return req;
    }
};

static std::string json_get_string(const std::string& json, const std::string& key) {
    std::string search = "\"" + key + "\"";
    size_t pos = json.find(search);
    if (pos == std::string::npos) return "";
    
    pos = json.find(':', pos);
    if (pos == std::string::npos) return "";
    
    pos = json.find('"', pos);
    if (pos == std::string::npos) return "";
    
    // Walk forward, unescaping JSON escape sequences and stopping at the
    // closing (unescaped) double-quote.
    std::string result;
    for (size_t i = pos + 1; i < json.size(); ++i) {
        if (json[i] == '\\' && i + 1 < json.size()) {
            char next = json[i + 1];
            if      (next == '"')  result += '"';
            else if (next == '\\') result += '\\';
            else if (next == '/')  result += '/';
            else if (next == 'n')  result += '\n';
            else if (next == 'r')  result += '\r';
            else if (next == 't')  result += '\t';
            else if (next == 'b')  result += '\b';
            else if (next == 'f')  result += '\f';
            else if (next == 'u' && i + 5 < json.size()) {
                // \uXXXX — decode as UTF-8
                unsigned cp = 0;
                bool ok = true;
                for (int k = 0; k < 4; ++k) {
                    char h = json[i + 2 + k];
                    cp <<= 4;
                    if      (h >= '0' && h <= '9') cp |= (h - '0');
                    else if (h >= 'a' && h <= 'f') cp |= (h - 'a' + 10);
                    else if (h >= 'A' && h <= 'F') cp |= (h - 'A' + 10);
                    else { ok = false; break; }
                }
                if (ok) {
                    int extra_skip = 4; // skip past uXXXX (++i covers backslash, for-loop covers next)
                    // Handle surrogate pairs (\uD800-\uDBFF followed by \uDC00-\uDFFF)
                    if (cp >= 0xD800 && cp <= 0xDBFF && i + 11 < json.size() &&
                        json[i + 6] == '\\' && json[i + 7] == 'u') {
                        unsigned lo = 0;
                        bool ok2 = true;
                        for (int k = 0; k < 4; ++k) {
                            char h = json[i + 8 + k];
                            lo <<= 4;
                            if      (h >= '0' && h <= '9') lo |= (h - '0');
                            else if (h >= 'a' && h <= 'f') lo |= (h - 'a' + 10);
                            else if (h >= 'A' && h <= 'F') lo |= (h - 'A' + 10);
                            else { ok2 = false; break; }
                        }
                        if (ok2 && lo >= 0xDC00 && lo <= 0xDFFF) {
                            cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                            extra_skip = 10; // skip past uXXXX\uYYYY
                        }
                        // else: malformed surrogate, encode high surrogate as-is
                    }
                    // Encode code point as UTF-8
                    if (cp < 0x80) {
                        result += (char)cp;
                    } else if (cp < 0x800) {
                        result += (char)(0xC0 | (cp >> 6));
                        result += (char)(0x80 | (cp & 0x3F));
                    } else if (cp < 0x10000) {
                        result += (char)(0xE0 | (cp >> 12));
                        result += (char)(0x80 | ((cp >> 6) & 0x3F));
                        result += (char)(0x80 | (cp & 0x3F));
                    } else {
                        result += (char)(0xF0 | (cp >> 18));
                        result += (char)(0x80 | ((cp >> 12) & 0x3F));
                        result += (char)(0x80 | ((cp >> 6) & 0x3F));
                        result += (char)(0x80 | (cp & 0x3F));
                    }
                    i += extra_skip;
                } else {
                    result += '\\'; result += next; // malformed, pass through
                }
            }
            else { result += '\\'; result += next; }
            ++i;
        } else if (json[i] == '"') {
            break;
        } else {
            result += json[i];
        }
    }
    return result;
}

class TTSServer {
    PocketTTS& tts_;
    int port_;
    ptt_socket_t server_fd_ = PTT_INVALID_SOCKET;
    std::mutex tts_mutex_;
    
public:
    TTSServer(PocketTTS& tts, int port) : tts_(tts), port_(port) {}
    
    ~TTSServer() {
        if (server_fd_ != PTT_INVALID_SOCKET && server_fd_ == g_server_fd) {
            ptt_close(server_fd_);
            g_server_fd = PTT_INVALID_SOCKET;
        }
        server_fd_ = PTT_INVALID_SOCKET;
#ifdef _WIN32
        WSACleanup();
#endif
    }
    
    bool start() {
#ifdef _WIN32
        WSADATA wsa;
        if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
            std::cerr << "WSAStartup failed\n";
            return false;
        }
#endif
        server_fd_ = socket(AF_INET, SOCK_STREAM, 0);
        if (server_fd_ == PTT_INVALID_SOCKET) {
            std::cerr << "Failed to create socket\n";
            return false;
        }
        g_server_fd = server_fd_;
        
        int opt = 1;
        setsockopt(server_fd_, SOL_SOCKET, SO_REUSEADDR, (const char*)&opt, sizeof(opt));
        
        sockaddr_in addr{};
        addr.sin_family = AF_INET;
        addr.sin_addr.s_addr = INADDR_ANY;
        addr.sin_port = htons(port_);
        
        if (bind(server_fd_, (sockaddr*)&addr, sizeof(addr)) < 0) {
            std::cerr << "Failed to bind to port " << port_ << "\n";
            return false;
        }
        
        if (listen(server_fd_, 5) < 0) {
            std::cerr << "Failed to listen\n";
            return false;
        }
        
        std::cout << "TTS Server listening on http://localhost:" << port_ << "\n";
        std::cout << "Endpoints:\n";
        std::cout << "  POST /v1/audio/speech - OpenAI-compatible TTS (JSON: {\"input\": \"...\", \"voice\": \"...\"})\n";
        std::cout << "  POST /tts            - Streaming TTS (JSON: {\"text\": \"...\", \"voice\": \"...\"})\n";
        std::cout << "  GET  /health         - Health check\n";
        std::cout << "Press Ctrl+C to stop\n\n";
        
        return true;
    }
    
    void run() {
        while (g_server_running) {
            sockaddr_in client_addr{};
            socklen_t client_len = sizeof(client_addr);
            
            ptt_socket_t client_fd = accept(server_fd_, (sockaddr*)&client_addr, &client_len);
            if (client_fd == PTT_INVALID_SOCKET) break;
            
#ifdef _WIN32
            DWORD tv = 30000;  // milliseconds
            setsockopt(client_fd, SOL_SOCKET, SO_RCVTIMEO, (const char*)&tv, sizeof(tv));
#else
            struct timeval tv;
            tv.tv_sec = 30;
            tv.tv_usec = 0;
            setsockopt(client_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
#endif
            
            handle_request(client_fd);
            ptt_close(client_fd);
        }
    }
    
private:
    static bool ptt_send(ptt_socket_t fd, const void* data, size_t len) {
        int flags = 0;
#ifdef MSG_NOSIGNAL
        flags |= MSG_NOSIGNAL;
#endif
        const char* ptr = static_cast<const char*>(data);
        while (len > 0) {
            ssize_t sent = send(fd, ptr, static_cast<int>(len), flags);
            if (sent <= 0) return false;
            ptr += sent;
            len -= static_cast<size_t>(sent);
        }
        return true;
    }
    
    void send_response(ptt_socket_t fd, int status, const std::string& content_type, const std::string& body) {
        std::string status_text = (status == 200) ? "OK" : (status == 404) ? "Not Found" : "Bad Request";
        std::ostringstream resp;
        resp << "HTTP/1.1 " << status << " " << status_text << "\r\n";
        resp << "Content-Type: " << content_type << "\r\n";
        resp << "Content-Length: " << body.size() << "\r\n";
        resp << "Access-Control-Allow-Origin: *\r\n";
        resp << "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n";
        resp << "Access-Control-Allow-Headers: Content-Type, Authorization\r\n";
        resp << "\r\n";
        resp << body;
        
        std::string data = resp.str();
        ptt_send(fd, data.c_str(), data.size());
    }
    
    void send_binary_response(ptt_socket_t fd, const std::string& content_type, const std::vector<uint8_t>& body) {
        send_binary_response(fd, content_type, body.data(), body.size());
    }
    
    void send_binary_response(ptt_socket_t fd, const std::string& content_type, const void* data, size_t len) {
        std::ostringstream resp;
        resp << "HTTP/1.1 200 OK\r\n";
        resp << "Content-Type: " << content_type << "\r\n";
        resp << "Content-Length: " << len << "\r\n";
        resp << "Access-Control-Allow-Origin: *\r\n";
        resp << "Access-Control-Allow-Headers: Content-Type, Authorization\r\n";
        resp << "\r\n";
        
        std::string header = resp.str();
        ptt_send(fd, header.c_str(), header.size());
        ptt_send(fd, data, len);
    }
    
    // Encode float PCM samples as a WAV file in memory
    static std::vector<uint8_t> wav_encode(const float* samples, size_t count, int sample_rate) {
        uint32_t data_size = count * sizeof(float);
        uint32_t file_size = 36 + data_size;
        
        std::vector<uint8_t> buf(44 + data_size);
        auto w = [&](size_t off, const void* src, size_t n) { memcpy(buf.data() + off, src, n); };
        auto w32 = [&](size_t off, uint32_t v) { memcpy(buf.data() + off, &v, 4); };
        auto w16 = [&](size_t off, uint16_t v) { memcpy(buf.data() + off, &v, 2); };
        
        w(0, "RIFF", 4);
        w32(4, file_size);
        w(8, "WAVE", 4);
        w(12, "fmt ", 4);
        w32(16, 16);                            // fmt chunk size
        w16(20, 3);                             // IEEE float
        w16(22, 1);                             // mono
        w32(24, sample_rate);
        w32(28, sample_rate * sizeof(float));   // byte rate
        w16(32, sizeof(float));                 // block align
        w16(34, 32);                            // bits per sample
        w(36, "data", 4);
        w32(40, data_size);
        memcpy(buf.data() + 44, samples, data_size);
        
        return buf;
    }
    
    bool send_chunked_header(ptt_socket_t fd, const std::string& content_type) {
        std::ostringstream resp;
        resp << "HTTP/1.1 200 OK\r\n";
        resp << "Content-Type: " << content_type << "\r\n";
        resp << "Transfer-Encoding: chunked\r\n";
        resp << "Access-Control-Allow-Origin: *\r\n";
        resp << "\r\n";
        
        std::string data = resp.str();
        return ptt_send(fd, data.c_str(), data.size());
    }
    
    bool send_chunk(ptt_socket_t fd, const void* data, size_t len) {
        char size_buf[32];
        snprintf(size_buf, sizeof(size_buf), "%zx\r\n", len);
        if (!ptt_send(fd, size_buf, strlen(size_buf))) return false;
        if (!ptt_send(fd, data, len)) return false;
        return ptt_send(fd, "\r\n", 2);
    }
    
    bool send_final_chunk(ptt_socket_t fd) {
        return ptt_send(fd, "0\r\n\r\n", 5);
    }
    
    void handle_request(ptt_socket_t client_fd) {
        auto req = HttpRequest::parse(client_fd);
        
        char client_ip[INET_ADDRSTRLEN];
        sockaddr_in addr;
        socklen_t len = sizeof(addr);
        getpeername(client_fd, (sockaddr*)&addr, &len);
        inet_ntop(AF_INET, &addr.sin_addr, client_ip, sizeof(client_ip));
        std::cout << client_ip << " " << req.method << " " << req.path << "\n";
        
        if (req.method == "OPTIONS") {
            send_response(client_fd, 200, "text/plain", "");
            return;
        }
        
        if (req.method == "GET" && req.path == "/health") {
            send_response(client_fd, 200, "application/json", "{\"status\":\"ok\"}");
        }
        else if (req.method == "POST" && req.path == "/tts") {
            std::string text = json_get_string(req.body, "text");
            std::string voice = json_get_string(req.body, "voice");
            
            if (text.empty() || voice.empty()) {
                send_response(client_fd, 400, "application/json", "{\"error\":\"Missing text or voice\"}");
                return;
            }
            
            auto start = std::chrono::high_resolution_clock::now();
            std::cout << "  Generating: \"" << text << "\" with voice '" << voice << "'\n";
            
            try {
                send_chunked_header(client_fd, "audio/pcm;rate=24000;encoding=float;bits=32");
                
                bool first_chunk = true;
                bool client_disconnected = false;
                size_t total_samples = 0;
                
                {
                    std::lock_guard<std::mutex> lock(tts_mutex_);
                    tts_.stream(text, voice, [&](const float* samples, size_t n) {
                        if (first_chunk) {
                            auto now = std::chrono::high_resolution_clock::now();
                            double latency = std::chrono::duration<double, std::milli>(now - start).count();
                            std::cout << "  First chunk latency: " << std::fixed << std::setprecision(0) << latency << "ms\n";
                            first_chunk = false;
                        }
                        if (!send_chunk(client_fd, samples, n * sizeof(float))) {
                            client_disconnected = true;
                            return false; // triggers stream() abort path
                        }
                        total_samples += n;
                        return true;
                    });
                }
                
                if (client_disconnected) {
                    std::cout << "  Client disconnected during stream\n";
                } else {
                    send_final_chunk(client_fd);
                }
                
                auto end = std::chrono::high_resolution_clock::now();
                double elapsed = std::chrono::duration<double>(end - start).count();
                double duration = double(total_samples) / PocketTTS::SR;
                std::cout << "  Done: " << std::fixed << std::setprecision(2) << duration << "s audio in " << elapsed << "s (RTFx: " << duration/elapsed << "x)\n";
            } catch (const std::exception& e) {
                send_response(client_fd, 400, "application/json", "{\"error\":\"" + std::string(e.what()) + "\"}");
            }
        }
        else if (req.method == "POST" && req.path == "/v1/audio/speech") {
            // OpenAI-compatible TTS endpoint
            // Accepts: { "model": "...", "input": "...", "voice": "...", "response_format": "wav"|"pcm" }
            // "model" and "speed" are accepted but ignored.
            std::string text = json_get_string(req.body, "input");
            std::string voice = json_get_string(req.body, "voice");
            std::string format = json_get_string(req.body, "response_format");
            if (format.empty()) format = "wav";
            
            if (text.empty() || voice.empty()) {
                send_response(client_fd, 400, "application/json", 
                    "{\"error\":{\"message\":\"Missing 'input' or 'voice'\",\"type\":\"invalid_request_error\"}}");
                return;
            }
            
            if (format != "wav" && format != "pcm") {
                send_response(client_fd, 400, "application/json",
                    "{\"error\":{\"message\":\"Unsupported response_format. Use 'wav' or 'pcm'.\",\"type\":\"invalid_request_error\"}}");
                return;
            }
            
            auto start = std::chrono::high_resolution_clock::now();
            std::cout << "  [OpenAI] Generating: \"" << text << "\" with voice '" << voice << "' (format: " << format << ")\n";
            
            try {
                AudioData audio;
                {
                    std::lock_guard<std::mutex> lock(tts_mutex_);
                    audio = tts_.generate(text, voice);
                }
                
                auto end = std::chrono::high_resolution_clock::now();
                double elapsed = std::chrono::duration<double>(end - start).count();
                double duration = audio.duration_sec();
                std::cout << "  Done: " << std::fixed << std::setprecision(2) << duration << "s audio in " << elapsed << "s (RTFx: " << duration/elapsed << "x)\n";
                
                if (format == "pcm") {
                    send_binary_response(client_fd, "audio/pcm",
                        audio.samples.data(), audio.samples.size() * sizeof(float));
                } else {
                    auto wav = wav_encode(audio.samples.data(), audio.samples.size(), PocketTTS::SR);
                    send_binary_response(client_fd, "audio/wav", wav);
                }
            } catch (const std::exception& e) {
                send_response(client_fd, 400, "application/json",
                    "{\"error\":{\"message\":\"" + std::string(e.what()) + "\",\"type\":\"server_error\"}}");
            }
        }
        else {
            send_response(client_fd, 404, "application/json", "{\"error\":\"Not found\"}");
        }
    }
};

} // namespace pocket_tts

// ════════════════════════════════════════════════════════════════════════════
// C API (FFI)
// ════════════════════════════════════════════════════════════════════════════

extern "C" {

void* ptt_create(const char* models_dir, const char* voices_dir,
                 const char* tokenizer_path, const char* precision,
                 float temperature, int lsd_steps, int num_threads) {
    try {
        pocket_tts::Config cfg;
        if (models_dir) cfg.models_dir = models_dir;
        if (voices_dir) cfg.voices_dir = voices_dir;
        if (tokenizer_path) cfg.tokenizer_path = tokenizer_path;
        if (precision) cfg.precision = precision;
        cfg.temperature = temperature;
        cfg.lsd_steps = lsd_steps;
        cfg.num_threads = num_threads;
        return new pocket_tts::PocketTTS(cfg);
    } catch (const std::exception& e) {
        std::cerr << "[pocket-tts] init error: " << e.what() << "\n";
        return nullptr;
    }
}

double ptt_warmup(void* handle) {
    if (!handle) return -1;
    try {
        return static_cast<pocket_tts::PocketTTS*>(handle)->warmup();
    } catch (const std::exception& e) {
        std::cerr << "[pocket-tts] warmup error: " << e.what() << "\n";
        return -1;
    }
}

void ptt_free_audio(float* samples) {
    free(samples);
}

int ptt_encode_voice_file(void* handle, const char* audio_path,
                          float** out_embedding, int* out_frames, int* out_dimensions) {
    if (!handle || !audio_path || !out_embedding || !out_frames || !out_dimensions) return -1;
    *out_embedding = nullptr;
    *out_frames = 0;
    *out_dimensions = 0;
    try {
        // Manager inputs commonly reuse temporary names such as voice.wav.
        // Return a fresh encoding instead of the CLI's filename-based cache.
        auto voice = static_cast<pocket_tts::PocketTTS*>(handle)->encode_voice(
            std::string(audio_path), false);
        if (voice.shape.size() != 3 || voice.shape[0] != 1 ||
                voice.shape[1] <= 0 || voice.shape[2] <= 0 || voice.data.empty()) {
            return -1;
        }
        float* copy = static_cast<float*>(malloc(voice.data.size() * sizeof(float)));
        if (!copy) return -1;
        std::memcpy(copy, voice.data.data(), voice.data.size() * sizeof(float));
        *out_embedding = copy;
        *out_frames = static_cast<int>(voice.shape[1]);
        *out_dimensions = static_cast<int>(voice.shape[2]);
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "[pocket-tts] encode voice error: " << e.what() << "\n";
        return -1;
    }
}

void ptt_destroy(void* handle) {
    delete static_cast<pocket_tts::PocketTTS*>(handle);
}

// ── Streaming API ───────────────────────────────────────────────────────────

struct ptt_stream_ctx {
    std::thread thread;
    std::mutex mtx;
    std::condition_variable cv;
    std::deque<std::pair<float*, size_t>> chunks;
    bool done = false;
    std::atomic<bool> aborted{false};
};

int ptt_set_text_options(void* handle, int pad_short, int short_eos, int long_eos) {
    if (!handle || (pad_short != 0 && pad_short != 1)) return -1;
    try {
        static_cast<pocket_tts::PocketTTS*>(handle)->set_text_options(pad_short != 0, short_eos, long_eos);
        return 0;
    } catch (...) { return -1; }
}

int ptt_set_verbatim_text(void* handle, int enabled) {
    if (!handle || (enabled != 0 && enabled != 1)) return -1;
    try {
        static_cast<pocket_tts::PocketTTS*>(handle)->set_verbatim_text(enabled != 0);
        return 0;
    } catch (...) { return -1; }
}

int ptt_set_eos_startup_frames(void* handle, int frames) {
    if (!handle) return -1;
    try {
        static_cast<pocket_tts::PocketTTS*>(handle)->set_eos_startup_frames(frames);
        return 0;
    } catch (...) { return -1; }
}

// Caller must join its stream with ptt_stream_end before reading this owned
// buffer. It is valid until the next stream starts; no text or speaker data.
const char* ptt_get_last_stream_trace(void* handle) {
    if (!handle) return nullptr;
    return static_cast<pocket_tts::PocketTTS*>(handle)->last_stream_trace().c_str();
}

int ptt_set_snapshot_compaction(void* handle, int enabled) {
    if (!handle || (enabled != 0 && enabled != 1)) return -1;
    try {
        static_cast<pocket_tts::PocketTTS*>(handle)->set_snapshot_compaction(enabled != 0);
        return 0;
    } catch (...) { return -1; }
}

int ptt_set_generation_options(void* handle, float temperature, int lsd_steps, float eos_threshold,
                               int eos_extra_frames, int first_chunk_frames,
                               int max_chunk_frames, int append_terminal_punctuation) {
    if (!handle) return -1;
    try {
        static_cast<pocket_tts::PocketTTS*>(handle)->set_generation_options(
            temperature, lsd_steps, eos_threshold, eos_extra_frames,
            first_chunk_frames, max_chunk_frames,
            append_terminal_punctuation != 0);
        return 0;
    } catch (...) {
        return -1;
    }
}

void* ptt_stream_start(void* handle, const char* text, const char* voice) {
    if (!handle || !text || !voice) return nullptr;
    auto* tts = static_cast<pocket_tts::PocketTTS*>(handle);
    auto* ctx = new ptt_stream_ctx();

    ctx->thread = std::thread([tts, t = std::string(text), v = std::string(voice), ctx]() {
        try {
            tts->stream(t, v, [ctx](const float* samples, size_t n) -> bool {
                float* copy = static_cast<float*>(malloc(n * sizeof(float)));
                if (!copy) return false;
                std::memcpy(copy, samples, n * sizeof(float));
                {
                    std::lock_guard<std::mutex> lock(ctx->mtx);
                    if (ctx->aborted.load()) { free(copy); return false; }
                    ctx->chunks.push_back({copy, n});
                }
                ctx->cv.notify_one();
                return true;
            }, 500, [ctx]() { return ctx->aborted.load(); });
        } catch (const std::exception& e) {
            std::cerr << "[pocket-tts] stream error: " << e.what() << "\n";
        }
        {
            std::lock_guard<std::mutex> lock(ctx->mtx);
            ctx->done = true;
        }
        ctx->cv.notify_one();
    });

    return ctx;
}

void* ptt_stream_start_embedding(void* handle, const char* text,
                                 const float* embedding, int frames, int dimensions) {
    if (!handle || !text || !embedding || frames <= 0 || dimensions <= 0) return nullptr;
    auto* tts = static_cast<pocket_tts::PocketTTS*>(handle);
    auto* ctx = new ptt_stream_ctx();
    std::vector<float> data(embedding, embedding + size_t(frames) * size_t(dimensions));
    pocket_tts::Tensor voice(std::move(data), {1, frames, dimensions});

    ctx->thread = std::thread([tts, t = std::string(text), v = std::move(voice), ctx]() mutable {
        try {
            tts->stream(t, v, [ctx](const float* samples, size_t n) -> bool {
                if (ctx->aborted.load()) return false;
                float* copy = static_cast<float*>(malloc(n * sizeof(float)));
                if (!copy) return false;
                std::memcpy(copy, samples, n * sizeof(float));
                {
                    std::lock_guard<std::mutex> lock(ctx->mtx);
                    if (ctx->aborted.load()) { free(copy); return false; }
                    ctx->chunks.push_back({copy, n});
                }
                ctx->cv.notify_one();
                return true;
            }, 500, [ctx]() { return ctx->aborted.load(); });
        } catch (const std::exception& e) {
            std::cerr << "[pocket-tts] stream error: " << e.what() << "\n";
        }
        {
            std::lock_guard<std::mutex> lock(ctx->mtx);
            ctx->done = true;
        }
        ctx->cv.notify_one();
    });
    return ctx;
}

int ptt_prepare_embedding_cache(void* handle, const float* embedding,
                                int frames, int dimensions, const char* cache_path) {
    if (!handle || !embedding || frames <= 0 || dimensions <= 0 || !cache_path) return -1;
    try {
        std::vector<float> data(embedding, embedding + size_t(frames) * size_t(dimensions));
        pocket_tts::Tensor voice(std::move(data), {1, frames, dimensions});
        return static_cast<pocket_tts::PocketTTS*>(handle)->prepare_voice_cache(
            voice, std::string(cache_path)) ? 0 : -1;
    } catch (const std::exception& e) {
        std::cerr << "[pocket-tts] prepare embedding cache error: " << e.what() << "\n";
        return -1;
    }
}

void* ptt_stream_start_embedding_cached(void* handle, const char* text,
                                        const float* embedding, int frames, int dimensions,
                                        const char* cache_path) {
    if (!handle || !text || !embedding || frames <= 0 || dimensions <= 0 || !cache_path) return nullptr;
    auto* tts = static_cast<pocket_tts::PocketTTS*>(handle);
    auto* ctx = new ptt_stream_ctx();
    std::vector<float> data(embedding, embedding + size_t(frames) * size_t(dimensions));
    pocket_tts::Tensor voice(std::move(data), {1, frames, dimensions});

    ctx->thread = std::thread([
        tts, t = std::string(text), v = std::move(voice),
        cache = std::string(cache_path), ctx
    ]() mutable {
        try {
            tts->stream(t, v, [ctx](const float* samples, size_t n) -> bool {
                if (ctx->aborted.load()) return false;
                float* copy = static_cast<float*>(malloc(n * sizeof(float)));
                if (!copy) return false;
                std::memcpy(copy, samples, n * sizeof(float));
                {
                    std::lock_guard<std::mutex> lock(ctx->mtx);
                    if (ctx->aborted.load()) { free(copy); return false; }
                    ctx->chunks.push_back({copy, n});
                }
                ctx->cv.notify_one();
                return true;
            }, 500, [ctx]() { return ctx->aborted.load(); }, false, cache);
        } catch (const std::exception& e) {
            std::cerr << "[pocket-tts] cached embedding stream error: " << e.what() << "\n";
        }
        {
            std::lock_guard<std::mutex> lock(ctx->mtx);
            ctx->done = true;
        }
        ctx->cv.notify_one();
    });
    return ctx;
}

int ptt_stream_read(void* stream_ctx, float** out_samples, int* out_len) {
    if (!stream_ctx || !out_samples || !out_len) return -1;
    auto* ctx = static_cast<ptt_stream_ctx*>(stream_ctx);

    std::unique_lock<std::mutex> lock(ctx->mtx);
    ctx->cv.wait(lock, [ctx]{ return !ctx->chunks.empty() || ctx->done || ctx->aborted.load(); });

    if (!ctx->chunks.empty()) {
        auto [ptr, len] = ctx->chunks.front();
        ctx->chunks.pop_front();
        *out_samples = ptr;
        *out_len = static_cast<int>(len);
        return 1;
    }
    return 0;
}

void ptt_stream_cancel(void* stream_ctx) {
    if (!stream_ctx) return;
    auto* ctx = static_cast<ptt_stream_ctx*>(stream_ctx);
    ctx->aborted.store(true);
    ctx->cv.notify_all();
}

void ptt_stream_end(void* stream_ctx) {
    if (!stream_ctx) return;
    auto* ctx = static_cast<ptt_stream_ctx*>(stream_ctx);
    {
        std::lock_guard<std::mutex> lock(ctx->mtx);
        ctx->aborted.store(true);
    }
    ctx->cv.notify_all();
    if (ctx->thread.joinable()) ctx->thread.join();
    for (auto& [ptr, len] : ctx->chunks) free(ptr);
    delete ctx;
}

} // extern "C"

// ════════════════════════════════════════════════════════════════════════════
// CLI + HTTP Server Entry Point
// ════════════════════════════════════════════════════════════════════════════

#ifndef PTT_SHARED_LIB

static void signal_handler(int sig) {
    (void)sig;
    pocket_tts::g_server_running = false;
    if (pocket_tts::g_server_fd != PTT_INVALID_SOCKET) {
        ptt_close(pocket_tts::g_server_fd);
        pocket_tts::g_server_fd = PTT_INVALID_SOCKET;
    }
    std::cout << "\nShutting down...\n";
}

int main(int argc, char* argv[]) {
    pocket_tts::Config cfg;
    bool stdout_output = false;
    bool server_mode = false;
    int server_port = 8080;
    std::string text, voice, output;
    int pos = 0;
    
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto next = [&]() -> char* {
            if (++i >= argc) { std::cerr << "Missing value for " << a << "\n"; exit(1); }
            return argv[i];
        };
        if (a == "-h" || a == "--help") {
            std::cerr << "Usage: " << argv[0] << " [OPTIONS] TEXT VOICE [OUTPUT]\n"
                "       " << argv[0] << " --server [OPTIONS]\n"
                "\nOptions:\n"
                "  --precision <int8|fp32>  Model precision (default: int8)\n"
                "  --temperature <float>    Sampling temperature (default: 0.7)\n"
                "  --lsd-steps <int>        Flow matching steps (default: 1)\n"
                "  --threads <int>          Total thread budget (default: 0 = half cores)\n"
                "  --models-dir <path>      ONNX models directory (default: models)\n"
                "  --voices-dir <path>      Voice samples directory (default: voices)\n"
                "  --tokenizer <path>       Tokenizer path (default: models/tokenizer.model)\n"
                "  --eos-threshold <float>  EOS detection threshold (default: -4.0)\n"
                "  --noise-clamp <float>    Noise clamp value (default: 0, disabled)\n"
                "  --eos-extra <int>        Extra frames after EOS (default: -1, auto)\n"
                "  --first-chunk <int>      Frames in first decode chunk (default: 1)\n"
                "  --max-chunk <int>        Max frames per decode chunk (default: 15)\n"
                "  --no-cache               Disable all disk caching (.emb and .kv files)\n"
                "\nOutput:\n"
                "  --stdout                 Output raw f32le PCM to stdout (for piping)\n"
                "  --verbose                Enable verbose output\n"
                "  --profile                Show profiling report with first-chunk latency\n"
                "\nServer mode:\n"
                "  --server                 Start HTTP server (models prewarmed on startup)\n"
                "  --port <port>            Server port (default: 8080)\n";
            return 0;
        }
        else if (a == "--precision") cfg.precision = next();
        else if (a == "--temperature") cfg.temperature = std::stof(next());
        else if (a == "--lsd-steps") cfg.lsd_steps = std::stoi(next());
        else if (a == "--threads") cfg.num_threads = std::stoi(next());
        else if (a == "--models-dir") cfg.models_dir = next();
        else if (a == "--voices-dir") cfg.voices_dir = next();
        else if (a == "--tokenizer") cfg.tokenizer_path = next();
        else if (a == "--eos-threshold") cfg.eos_threshold = std::stof(next());
        else if (a == "--noise-clamp") cfg.noise_clamp = std::stof(next());
        else if (a == "--eos-extra") cfg.eos_extra_frames = std::stoi(next());
        else if (a == "--first-chunk") cfg.first_chunk_frames = std::stoi(next());
        else if (a == "--max-chunk") cfg.max_chunk_frames = std::stoi(next());
        else if (a == "--no-cache") cfg.voice_cache = false;
        else if (a == "--stdout") stdout_output = true;
        else if (a == "--verbose") cfg.verbose = true;
        else if (a == "--profile") pocket_tts::g_prof.enabled = true;
        else if (a == "--server") server_mode = true;
        else if (a == "--port") server_port = std::stoi(next());
        else if (a[0] == '-') { std::cerr << "Unknown: " << a << "\n"; return 1; }
        else { if (pos == 0) text = a; else if (pos == 1) voice = a; else if (pos == 2) output = a; pos++; }
    }
    
    if (!server_mode) {
        if (pos < 2) { std::cerr << "Need: TEXT VOICE [OUTPUT]\n"; return 1; }
        if (pos < 3 && !stdout_output) { std::cerr << "Need OUTPUT file (or use --stdout)\n"; return 1; }
        
        if (stdout_output) {
            cfg.verbose = false;
            pocket_tts::g_prof.enabled = false;
        }
    }
    
    try {
        int threads = cfg.num_threads ? cfg.num_threads : std::max(2, int(std::thread::hardware_concurrency()) / 2);
        
        if (!stdout_output) {
            std::cerr << "Loading (precision=" << cfg.precision << ", threads=" << threads << ")...\n";
        }
        
        auto t0 = std::chrono::high_resolution_clock::now();
        pocket_tts::PocketTTS tts(cfg);
        auto elapsed = [&]() { return std::chrono::duration<double>(std::chrono::high_resolution_clock::now() - t0).count(); };
        
        if (!stdout_output) {
            std::cerr << "  Loaded in " << std::fixed << std::setprecision(2) << elapsed() << "s\n";
        }
        
        if (server_mode) {
            double warmup_ms = tts.warmup();
            std::cerr << "  Warmup in " << std::fixed << std::setprecision(0) << warmup_ms << "ms\n";
            
            signal(SIGINT, signal_handler);
            signal(SIGTERM, signal_handler);
#ifndef _WIN32
            signal(SIGPIPE, SIG_IGN);
#endif
            
            pocket_tts::TTSServer server(tts, server_port);
            if (!server.start()) return 1;
            server.run();
        }
        else {
            tts.reset_profiling();
            
            if (!stdout_output) {
                std::cerr << "Generating: \"" << text << "\" with " << voice << "\n";
            }
            t0 = std::chrono::high_resolution_clock::now();
            
            pocket_tts::AudioData audio;
            double first_chunk_latency = 0;
            
            if (stdout_output) {
#ifdef _WIN32
                _setmode(_fileno(stdout), _O_BINARY);
#endif
                size_t total_samples = 0;
                bool first = true;
                tts.stream(text, voice, [&](const float* s, size_t n) {
                    if (first) {
                        first_chunk_latency = std::chrono::duration<double, std::milli>(
                            std::chrono::high_resolution_clock::now() - t0).count();
                        first = false;
                    }
                    fwrite(s, sizeof(float), n, stdout);
                    fflush(stdout);
                    total_samples += n;
                    return true;
                });
                audio.sample_rate = pocket_tts::PocketTTS::SR;
                audio.samples.resize(total_samples);
            } else {
                if (pocket_tts::g_prof.enabled) {
                    std::vector<float> samples;
                    bool first = true;
                    tts.stream(text, voice, [&](const float* s, size_t n) {
                        if (first) {
                            first_chunk_latency = std::chrono::duration<double, std::milli>(
                                std::chrono::high_resolution_clock::now() - t0).count();
                            first = false;
                        }
                        samples.insert(samples.end(), s, s + n);
                        return true;
                    });
                    audio = {std::move(samples), pocket_tts::PocketTTS::SR};
                } else {
                    audio = tts.generate(text, voice);
                }
            }
            
            double gen_time = elapsed();
            double duration = audio.duration_sec();
            
            if (!stdout_output) {
                std::cerr << "  " << std::fixed << std::setprecision(2) 
                          << duration << "s audio in " << gen_time << "s (RTFx: " << duration / gen_time << "x)\n";
                if (pocket_tts::g_prof.enabled) {
                    std::cerr << "  First chunk latency: " << std::fixed << std::setprecision(0) 
                              << first_chunk_latency << "ms\n";
                }
                pocket_tts::PocketTTS::save_audio(audio, output);
                std::cerr << "  Saved: " << output << "\n";
            } else {
                std::cerr << "  " << std::fixed << std::setprecision(2)
                          << duration << "s audio in " << gen_time << "s (RTFx: " << duration / gen_time << "x)\n";
                if (pocket_tts::g_prof.enabled) {
                    std::cerr << "  First chunk latency: " << std::fixed << std::setprecision(0) 
                              << first_chunk_latency << "ms\n";
                }
            }
            
            if (pocket_tts::g_prof.enabled) {
                tts.print_profiling_report();
            }
        }
        
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << "\n";
        return 1;
    }
}

#endif // PTT_SHARED_LIB
