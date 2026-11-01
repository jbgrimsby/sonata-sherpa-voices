/* Modified by Sonata Sherpa Voices in October 2026 for Windows portability
 * and caller-supplied eSpeak data discovery. Distributed under GPLv3. */
#define _POSIX_C_SOURCE 200809L

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <espeak-ng/speak_lib.h>

#if defined(__unix__) || defined(__APPLE__)
#  include <fcntl.h>
#  include <unistd.h>
#  include <sys/mman.h>
#  include <sys/stat.h>
#  define HAVE_MMAP 1
#endif

#include "itofs.h"

#define MAX_TOKENS      400      // Must match lim.max_tokens below (engine corpus uses <= 400)
#define PHONEME_BUF_LEN 2048     // Max length of the IPA string produced by espeak-ng
#define MAX_SECONDS     30       // Safety cap on generated audio length
#define DEFAULT_OUTPUT  "output.wav"
#define DEFAULT_SR      16000
#define DEFAULT_SEED    42
#define DEFAULT_CHUNK   4        // Frames per itofs_next_chunk step (output is bit-identical for any value)

// StyleTTS 2 symbol table (from text.py). Index in this array == token id.
static const char *SYMBOLS[] = {
    "$", ";", ":", ",", ".", "!", "?", "¡", "¿", "—", "…", "\"", "«", "»", "“", "”", " ",
    "A","B","C","D","E","F","G","H","I","J","K","L","M","N","O","P","Q","R","S","T","U","V","W","X","Y","Z",
    "a","b","c","d","e","f","g","h","i","j","k","l","m","n","o","p","q","r","s","t","u","v","w","x","y","z",
    "ɑ","ɐ","ɒ","æ","ɓ","ʙ","β","ɔ","ɕ","ç","ɗ","ɖ","ð","ʤ","ə","ɘ","ɚ","ɛ","ɜ","ɝ","ɞ","ɟ","ʄ","ɡ","ɠ",
    "ɢ","ʛ","ɦ","ɧ","ħ","ɥ","ʜ","ɨ","ɪ","ʝ","ɭ","ɬ","ɫ","ɮ","ʟ","ɱ","ɯ","ɰ","ŋ","ɳ","ɲ","ɴ","ø","ɵ","ɸ",
    "θ","œ","ɶ","ʘ","ɹ","ɺ","ɾ","ɻ","ʀ","ʁ","ɽ","ʂ","ʃ","ʈ","ʧ","ʉ","ʊ","ʋ","ⱱ","ʌ","ɣ","ɤ","ʍ","χ","ʎ",
    "ʏ","ʑ","ʐ","ʒ","ʔ","ʡ","ʕ","ʢ","ǀ","ǁ","ǂ","ǃ","ˈ","ˌ","ː","ˑ","ʼ","ʴ","ʰ","ʱ","ʲ","ʷ","ˠ","ˤ","˞",
    "↓","↑","→","↗","↘","'","̩","'","ᵻ"
};
static const int NUM_SYMBOLS = (int)(sizeof(SYMBOLS) / sizeof(SYMBOLS[0]));

// Punctuation symbols that espeak-ng drops from its output; we re-insert them ourselves
// so the model still sees the pauses/intonation cues they imply.
static const char *PUNCT[] = {
    ";", ":", ",", ".", "!", "?", "¡", "¿", "—", "…", "\"", "«", "»", "“", "”"
};
static const int NUM_PUNCT = (int)(sizeof(PUNCT) / sizeof(PUNCT[0]));

static int s_espeak_ready = 0;   // Tracks whether espeak-ng was initialised (for cleanup)
static const char *s_espeak_data_parent = ".";

/* ------------------------------------------------------------------ */
/* Symbol lookup (open-addressing hash table, built once at startup)   */
/* ------------------------------------------------------------------ */

#define SYM_TABLE_BITS 9
#define SYM_TABLE_SIZE (1 << SYM_TABLE_BITS)   // 512 slots for ~180 symbols -> low load factor

typedef struct {
    uint32_t key;   // UTF-8 bytes (1..4) packed big-endian into a uint32
    int      id;    // Token id, or -1 for an empty slot
} sym_entry_t;

static sym_entry_t s_sym_table[SYM_TABLE_SIZE];

// Pack up to 4 UTF-8 bytes into a single integer key.
static uint32_t pack_utf8(const char *s, size_t len) {
    uint32_t key = 0;
    for (size_t i = 0; i < len; i++) key = (key << 8) | (uint8_t)s[i];
    return key;
}

// Fibonacci hashing: cheap and spreads packed UTF-8 keys well.
static uint32_t sym_hash(uint32_t key) {
    return (key * 2654435761u) >> (32 - SYM_TABLE_BITS);
}

// Build the lookup table. Symbols are inserted in order, so later duplicates
// overwrite earlier ones (same behaviour as the Python dict in text.py).
static void build_symbol_table(void) {
    for (int i = 0; i < SYM_TABLE_SIZE; i++) s_sym_table[i].id = -1;

    for (int id = 0; id < NUM_SYMBOLS; id++) {
        uint32_t key = pack_utf8(SYMBOLS[id], strlen(SYMBOLS[id]));
        uint32_t slot = sym_hash(key);
        while (s_sym_table[slot].id != -1 && s_sym_table[slot].key != key) {
            slot = (slot + 1) & (SYM_TABLE_SIZE - 1);   // Linear probing
        }
        s_sym_table[slot].key = key;
        s_sym_table[slot].id = id;
    }
}

// Look up a UTF-8 symbol (1..4 bytes) and return its id, or -1 if unknown.
static int get_symbol_id(const char *symbol, size_t len) {
    if (len == 0 || len > 4) return -1;
    uint32_t key = pack_utf8(symbol, len);
    uint32_t slot = sym_hash(key);
    while (s_sym_table[slot].id != -1) {
        if (s_sym_table[slot].key == key) return s_sym_table[slot].id;
        slot = (slot + 1) & (SYM_TABLE_SIZE - 1);
    }
    return -1;
}

/* ------------------------------------------------------------------ */
/* Tokenisation                                                        */
/* ------------------------------------------------------------------ */

// Number of bytes in the UTF-8 sequence that starts with byte c (1 for invalid lead bytes).
static size_t utf8_seq_len(unsigned char c) {
    if ((c & 0x80) == 0x00) return 1;
    if ((c & 0xE0) == 0xC0) return 2;
    if ((c & 0xF0) == 0xE0) return 3;
    if ((c & 0xF8) == 0xF0) return 4;
    return 1; // Stray continuation byte: treat as a single (unknown) symbol
}

// Convert an IPA phoneme string into token ids. Returns the number of tokens written.
static int phonemes_to_ids_c(const char *ps, int *tok_buf, int max_tokens) {
    int count = 0;
    size_t remaining = strlen(ps);

    tok_buf[count++] = 0; // Leading pad token (id 0, "$")

    while (remaining > 0 && count < max_tokens) {
        size_t len = utf8_seq_len((unsigned char)*ps);
        if (len > remaining) len = remaining; // Truncated multi-byte sequence: never read past the end

        int id = get_symbol_id(ps, len);
        if (id >= 0) {
            tok_buf[count++] = id;
        } else {
            fprintf(stderr, "[!] Ignoring unknown symbol: '%.*s'\n", (int)len, ps);
        }

        ps += len;
        remaining -= len;
    }
    return count;
}

/* ------------------------------------------------------------------ */
/* espeak-ng text -> IPA                                               */
/* ------------------------------------------------------------------ */

// Initialise espeak-ng once. Returns 0 on success, -1 on failure.
#ifndef ITO_MANAGED_FRONTEND
static int espeak_setup(void) {
    if (s_espeak_ready) return 0;

    // Returns the sample rate on success, -1 on failure
    if (espeak_Initialize(AUDIO_OUTPUT_SYNCHRONOUS, 0, s_espeak_data_parent, espeakINITIALIZE_DONT_EXIT) < 0) {
        fprintf(stderr, "[-] espeak_Initialize failed\n");
        return -1;
    }
    if (espeak_SetVoiceByName("en-us") != EE_OK) {
        fprintf(stderr, "[-] Voice 'en-us' not found\n");
        espeak_Terminate();
        return -1;
    }
    s_espeak_ready = 1;
    return 0;
}

// Append n bytes of s to a bounded buffer. Returns 0 on success, -1 if it would not fit.
static int buf_append(char *buf, size_t cap, size_t *used, const char *s, size_t n) {
    if (*used + n >= cap) return -1;   // Keep room for the terminating NUL
    memcpy(buf + *used, s, n);
    *used += n;
    buf[*used] = '\0';
    return 0;
}

// If s starts with a punctuation symbol, return its byte length; otherwise 0.
static size_t punct_len(const char *s) {
    for (int i = 0; i < NUM_PUNCT; i++) {
        size_t n = strlen(PUNCT[i]);
        if (strncmp(s, PUNCT[i], n) == 0) return n;
    }
    return 0;
}

// Phonemise one punctuation-free chunk and append the result (space-separated) to out.
static int phonemize_chunk(const char *chunk, char *out, size_t cap, size_t *used) {
    const char *p = chunk;   // espeak advances p clause by clause and sets it to NULL at the end

    while (p && *p) {
        const char *clause = espeak_TextToPhonemes((const void **)&p, espeakCHARS_UTF8, espeakPHONEMES_IPA);
        if (!clause || !*clause) continue;

        if (*used > 0 && out[*used - 1] != ' ' && buf_append(out, cap, used, " ", 1) != 0) return -1;
        if (buf_append(out, cap, used, clause, strlen(clause)) != 0) return -1;
    }
    return 0;
}

// Text -> IPA string with punctuation preserved, e.g. "Hello, world." -> "həlˈoʊ, wˈɜːld."
// The text is split at punctuation marks; each piece goes through espeak-ng, and the
// punctuation symbol is appended verbatim afterwards (like phonemizer's preserve_punctuation).
// Returns 0 on success, -1 if the output buffer filled up (output is then truncated but valid).
static int text_to_phonemes(const char *text, char *out, size_t cap) {
    size_t used = 0;
    size_t clen = 0;
    int rc = 0;
    out[0] = '\0';

    char *chunk = malloc(strlen(text) + 1);   // Scratch buffer for the current punctuation-free piece
    if (!chunk) return -1;

    const char *s = text;
    for (;;) {
        size_t pl = (*s != '\0') ? punct_len(s) : 0;

        if (*s == '\0' || pl > 0) {
            chunk[clen] = '\0';
            if (clen > 0 && phonemize_chunk(chunk, out, cap, &used) != 0) { rc = -1; break; }
            clen = 0;

            if (*s == '\0') break;
            if (buf_append(out, cap, &used, s, pl) != 0) { rc = -1; break; }
            s += pl;
        } else {
            chunk[clen++] = *s++;
        }
    }

    free(chunk);
    return rc;
}

// Returns 1 if the text (ignoring trailing whitespace) already ends with a punctuation symbol.
static int ends_with_punct(const char *text) {
    size_t n = strlen(text);
    while (n > 0 && (text[n - 1] == ' ' || text[n - 1] == '\t' || text[n - 1] == '\n' || text[n - 1] == '\r')) n--;
    for (int i = 0; i < NUM_PUNCT; i++) {
        size_t pl = strlen(PUNCT[i]);
        if (n >= pl && strncmp(text + n - pl, PUNCT[i], pl) == 0) return 1;
    }
    return 0;
}

// Text -> IPA (via espeak-ng) -> token ids.
// The model was trained on sentences that end in punctuation; without a final mark the
// last phoneme is followed by noise. With auto_period set, a "." is appended when missing.
static int text_to_tokens_espeak(const char *text, int *tok_buf, int max_tokens, int auto_period) {
    if (espeak_setup() != 0) return 0;

    char *tmp = NULL;
    if (auto_period && !ends_with_punct(text)) {
        size_t n = strlen(text);
        tmp = malloc(n + 2);
        if (tmp) {
            memcpy(tmp, text, n);
            tmp[n] = '.';
            tmp[n + 1] = '\0';
            text = tmp;
            printf("[*] No final punctuation: appended '.' (use --no-auto-period to disable)\n");
        }
    }

    char phonemes[PHONEME_BUF_LEN];
    int trunc = text_to_phonemes(text, phonemes, sizeof(phonemes));
    free(tmp);
    if (trunc != 0) {
        fprintf(stderr, "[!] Phoneme buffer full, text truncated\n");
    }

    if (phonemes[0] == '\0') {
        fprintf(stderr, "[-] espeak-ng G2P conversion failed!\n");
        return 0;
    }

    printf("[*] Generated IPA phonemes: %s\n", phonemes);
    return phonemes_to_ids_c(phonemes, tok_buf, max_tokens);
}

/* ------------------------------------------------------------------ */
#endif /* ITO_MANAGED_FRONTEND */
/* WAV output                                                          */
/* ------------------------------------------------------------------ */

// Write integers explicitly in little-endian order so the file is valid on any host.
static void write_le16(FILE *f, uint16_t v) {
    uint8_t b[2] = { (uint8_t)(v & 0xFF), (uint8_t)(v >> 8) };
    fwrite(b, 1, 2, f);
}

static void write_le32(FILE *f, uint32_t v) {
    uint8_t b[4] = { (uint8_t)(v & 0xFF), (uint8_t)((v >> 8) & 0xFF),
                     (uint8_t)((v >> 16) & 0xFF), (uint8_t)((v >> 24) & 0xFF) };
    fwrite(b, 1, 4, f);
}

// Write a 44-byte PCM WAV header (mono, 16-bit).
static void write_wav_header(FILE *f, uint32_t data_bytes, uint32_t sample_rate) {
    const uint16_t channels = 1;
    const uint16_t bits_per_sample = 16;
    const uint16_t block_align = channels * (bits_per_sample / 8);
    const uint32_t byte_rate = sample_rate * block_align;

    fwrite("RIFF", 1, 4, f);
    write_le32(f, data_bytes + 36);
    fwrite("WAVE", 1, 4, f);
    fwrite("fmt ", 1, 4, f);
    write_le32(f, 16);              // fmt chunk size
    write_le16(f, 1);               // PCM
    write_le16(f, channels);
    write_le32(f, sample_rate);
    write_le32(f, byte_rate);
    write_le16(f, block_align);
    write_le16(f, bits_per_sample);
    fwrite("data", 1, 4, f);
    write_le32(f, data_bytes);
}

/* ------------------------------------------------------------------ */
/* Model file loading (mmap where available, malloc+fread otherwise)  */
/* ------------------------------------------------------------------ */

typedef struct {
    void  *data;
    size_t size;
    int    mapped;   // 1 = mmap'd, 0 = heap-allocated
} model_file_t;

// Portable fallback: read the whole file into heap memory.
static int model_file_read(const char *path, model_file_t *mf) {
    FILE *f = fopen(path, "rb");
    if (!f) { perror("[-] Cannot open model file"); return -1; }

    long len;
    if (fseek(f, 0, SEEK_END) != 0 || (len = ftell(f)) <= 0 || fseek(f, 0, SEEK_SET) != 0) {
        fprintf(stderr, "[-] Cannot determine model file size\n");
        fclose(f);
        return -1;
    }

    void *buf = malloc((size_t)len);
    if (!buf) {
        fprintf(stderr, "[-] Out of memory for model buffer\n");
        fclose(f);
        return -1;
    }
    if (fread(buf, 1, (size_t)len, f) != (size_t)len) {
        fprintf(stderr, "[-] Error reading model file\n");
        free(buf);
        fclose(f);
        return -1;
    }
    fclose(f);

    mf->data = buf;
    mf->size = (size_t)len;
    mf->mapped = 0;
    return 0;
}

// Open the model. With mmap the OS loads pages lazily, which cuts startup time and
// peak memory for large models. MAP_PRIVATE + PROT_WRITE gives copy-on-write pages,
// so it also works if itofs_model_init() patches the buffer in place.
static int model_file_open(const char *path, model_file_t *mf) {
#ifdef HAVE_MMAP
    int fd = open(path, O_RDONLY);
    if (fd >= 0) {
        struct stat st;
        if (fstat(fd, &st) == 0 && st.st_size > 0) {
            void *m = mmap(NULL, (size_t)st.st_size, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
            if (m != MAP_FAILED) {
                close(fd);
                mf->data = m;
                mf->size = (size_t)st.st_size;
                mf->mapped = 1;
                return 0;
            }
        }
        close(fd);
    }
    // Any failure above falls through to the plain read path (which reports errors)
#endif
    return model_file_read(path, mf);
}

static void model_file_close(model_file_t *mf) {
    if (!mf->data) return;
#ifdef HAVE_MMAP
    if (mf->mapped) { munmap(mf->data, mf->size); mf->data = NULL; return; }
#endif
    free(mf->data);
    mf->data = NULL;
}

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */

// Parse a token id from the command line; returns 0 on success.
static int parse_token(const char *s, int *out) {
    char *end = NULL;
    long v = strtol(s, &end, 10);
    if (end == s || *end != '\0' || v < 0 || v >= NUM_SYMBOLS) return -1;
    *out = (int)v;
    return 0;
}

// Load a demo (token list + style) from the model's "demos" blob, with bounds checking.
// Blob layout (int32): [n_demos] then per demo: [len][style][tok_0 .. tok_len-1]
static int load_demo(const void *buffer, size_t size, int choice,
                     int *tok_buf, int *token_count, int *style_idx) {
    const void *d = NULL; size_t nb = 0; int dt = 0;
    if (itofs_blob_find(buffer, size, "demos", &d, &nb, &dt) != 0 || dt != 2 || nb < 4) {
        fprintf(stderr, "[!] No 'demos' record found in model blob!\n");
        return -1;
    }

    const int32_t *r = (const int32_t *)d;
    size_t total = nb / sizeof(int32_t);   // Number of int32 values available
    int n_demos = r[0];
    if (n_demos <= 0) return -1;
    if (choice < 0 || choice >= n_demos) choice = 0;

    size_t p = 1;
    for (int k = 0; k < n_demos; k++) {
        if (p + 2 > total) return -1;      // Header would run past the blob
        int len = r[p];
        int style = r[p + 1];
        if (len < 0 || p + 2 + (size_t)len > total) return -1; // Tokens would run past the blob

        if (k == choice) {
            int n = (len > MAX_TOKENS) ? MAX_TOKENS : len;
            for (int i = 0; i < n; i++) tok_buf[i] = (int)r[p + 2 + i];
            *token_count = n;
            *style_idx = style;
            return 0;
        }
        p += 2 + (size_t)len;
    }
    return -1;
}

/* ------------------------------------------------------------------ */
/* Command line                                                        */
/* ------------------------------------------------------------------ */

typedef struct {
    uint32_t    seed;       // RNG seed for the synthesis (--seed)
    int         eos;        // Append a trailing pad token after text/phoneme input (--eos)
    int         style;      // Style bank index for text/phoneme modes (--style)
    int         chunk;      // Frames per synthesis step (--chunk); larger = fewer weight re-reads = faster offline
    int         auto_period; // 1: append "." to text that lacks final punctuation (--no-auto-period disables)
    int         act16;      // 1: 15-bit activations in the decoder (--act16), slower but closer to the float reference
    const char *out_path;   // Output WAV path (--out)
} options_t;

// Extract the optional flags and compact the remaining positional arguments in place
// (argv[0] is kept). Returns 0 on success, -1 on a malformed option.
static int parse_options(int *argc, char **argv, options_t *o) {
    int n = 1;
    for (int i = 1; i < *argc; i++) {
        if (strcmp(argv[i], "--seed") == 0) {
            if (i + 1 >= *argc) return -1;
            char *end = NULL;
            unsigned long v = strtoul(argv[++i], &end, 10);
            if (end == argv[i] || *end != '\0') return -1;
            o->seed = (uint32_t)v;
        } else if (strcmp(argv[i], "--out") == 0) {
            if (i + 1 >= *argc) return -1;
            o->out_path = argv[++i];
        } else if (strcmp(argv[i], "--eos") == 0) {
            o->eos = 1;
        } else if (strcmp(argv[i], "--no-auto-period") == 0) {
            o->auto_period = 0;
        } else if (strcmp(argv[i], "--act16") == 0) {
            o->act16 = 1;
        } else if (strcmp(argv[i], "--style") == 0 || strcmp(argv[i], "--chunk") == 0) {
            int is_style = (argv[i][2] == 's');
            if (i + 1 >= *argc) return -1;
            char *end = NULL;
            long v = strtol(argv[++i], &end, 10);
            if (end == argv[i] || *end != '\0' || v < (is_style ? 0 : 1) || v > 100000) return -1;
            if (is_style) o->style = (int)v; else o->chunk = (int)v;
        } else {
            argv[n++] = argv[i];
        }
    }
    *argc = n;
    return 0;
}

static void print_usage(const char *prog) {
    printf("Usage:\n");
    printf("  Text to speech : %s <model.bin> text \"Hello world\"\n", prog);
    printf("  IPA phonemes   : %s <model.bin> phonemes \"həl'oʊ\"\n", prog);
    printf("  Count tokens   : %s <model.bin> tokens \"Text to measure\"\n", prog);
    printf("  Custom tokens  : %s <model.bin> say <style_id> <t1> <t2> ...\n", prog);
    printf("  Play a demo    : %s <model.bin> [demo_index]\n", prog);
    printf("Options (anywhere on the command line):\n");
    printf("  --seed <n>     RNG seed (default %d)\n", DEFAULT_SEED);
    printf("  --out <file>   Output WAV file (default %s)\n", DEFAULT_OUTPUT);
    printf("  --eos          Append a trailing pad token (text/phonemes modes; the engine expects only a leading pad)\n");
    printf("  --style <n>    Style bank index for text/phonemes modes (default 0)\n");
    printf("  --chunk <n>    Frames per synthesis step (default %d; bigger is faster offline, same audio)\n", DEFAULT_CHUNK);
    printf("  --no-auto-period  Do not append \".\" to text without final punctuation\n");
    printf("  --act16        15-bit decoder activations (slower, higher fidelity)\n");
}

/* ------------------------------------------------------------------ */
/* Main                                                                */
/* ------------------------------------------------------------------ */

static itofs_model_t s_model;
static itofs_ctx_t s_ctx;

#ifndef ITO_MANAGED_FRONTEND
int main(int argc, char **argv) {
    int ret = 1;                 // Exit code: stays 1 until synthesis fully succeeds
    model_file_t model = {0};    // Raw model file
    void *hot_mem = NULL;        // Fast working memory for the engine
    void *bulk_mem = NULL;       // Bulk working memory for the engine
    FILE *wav_file = NULL;
    int16_t *pcm_buffer = NULL;  // One synthesis step of PCM

    int tok_buf[MAX_TOKENS];
    int token_count = 0;
    int style_idx = 0;
    int err;

    options_t opt;
    memset(&opt, 0, sizeof(opt));
    opt.seed = DEFAULT_SEED;
    opt.chunk = DEFAULT_CHUNK;
    opt.auto_period = 1;
    opt.out_path = DEFAULT_OUTPUT;
    if (parse_options(&argc, argv, &opt) != 0) {
        fprintf(stderr, "[-] Invalid option or missing option value\n");
        print_usage(argv[0]);
        return 1;
    }
    if (argc < 2) {
        print_usage(argv[0]);
        return 1;
    }

    build_symbol_table();

    const char *model_path = argv[1];
    printf("[*] Loading model: %s\n", model_path);

    if (model_file_open(model_path, &model) != 0) goto cleanup;

    err = itofs_model_init(&s_model, model.data, model.size);
    if (err != 0) {
        fprintf(stderr, "[-] itofs_model_init failed: %s (%d)\n", itofs_strerror(err), err);
        goto cleanup;
    }

    // The symbol table must match the model's vocabulary, or token ids would point at the wrong symbols
    if (s_model.n_vocab != NUM_SYMBOLS) {
        fprintf(stderr, "[!] Model vocabulary (%d) differs from the built-in symbol table (%d)\n",
                s_model.n_vocab, NUM_SYMBOLS);
    }
    if (opt.style >= s_model.n_styles) {
        fprintf(stderr, "[-] --style %d out of range (model has %d styles)\n", opt.style, s_model.n_styles);
        goto cleanup;
    }
    if (s_model.has_sp) {
        printf("[*] Note: this model predicts the style from the text; the style index is ignored\n");
    }

    if (argc >= 4 && strcmp(argv[2], "tokens") == 0) {
        int probe_tokens[PHONEME_BUF_LEN];
        int probe_count = text_to_tokens_espeak(
            argv[3], probe_tokens, PHONEME_BUF_LEN, opt.auto_period
        );
        printf("[+] Exact token count: %d; model limit: %d; result: %s\n",
               probe_count, MAX_TOKENS,
               probe_count <= MAX_TOKENS ? "fits" : "exceeds limit");
        ret = probe_count > 0 ? 0 : 1;
        goto cleanup;
    }

    // Reserve one slot for the optional trailing pad token
    const int text_limit = opt.eos ? MAX_TOKENS - 1 : MAX_TOKENS;

    // ---- Select input mode ----
    if (argc >= 4 && strcmp(argv[2], "text") == 0) {
        // Mode 1: plain text via libespeak-ng
        style_idx = opt.style;
        token_count = text_to_tokens_espeak(argv[3], tok_buf, text_limit, opt.auto_period);
        if (opt.eos && token_count > 0) tok_buf[token_count++] = 0;
        printf("[*] Text mode: \"%s\" -> %d tokens\n", argv[3], token_count);
    }
    else if (argc >= 4 && strcmp(argv[2], "phonemes") == 0) {
        // Mode 2: IPA phonemes supplied directly
        style_idx = opt.style;
        token_count = phonemes_to_ids_c(argv[3], tok_buf, text_limit);
        if (opt.eos && token_count > 0) tok_buf[token_count++] = 0;
        printf("[*] Phoneme mode: \"%s\" -> %d tokens\n", argv[3], token_count);
    }
    else if (argc >= 3 && strcmp(argv[2], "say") == 0) {
        // Mode 3: raw token ids (used exactly as given, no pad/EOS added)
        if (argc >= 4) style_idx = atoi(argv[3]);
        for (int i = 4; i < argc && token_count < MAX_TOKENS; i++) {
            if (parse_token(argv[i], &tok_buf[token_count]) != 0) {
                fprintf(stderr, "[-] Invalid token id: %s (expected 0..%d)\n", argv[i], NUM_SYMBOLS - 1);
                goto cleanup;
            }
            token_count++;
        }
    }
    else {
        // Mode 4: built-in demo stored in the model file
        int demo_choice = (argc >= 3) ? atoi(argv[2]) : 0;
        if (load_demo(model.data, model.size, demo_choice, tok_buf, &token_count, &style_idx) != 0) {
            fprintf(stderr, "[-] Could not load demo\n");
            goto cleanup;
        }
    }

    if (token_count == 0) {
        fprintf(stderr, "[-] No valid tokens to process!\n");
        goto cleanup;
    }

    // ---- Set up the engine ----
    itofs_limits_t lim;
    memset(&lim, 0, sizeof(lim));
    lim.max_tokens = MAX_TOKENS;
    lim.chunk_frames = opt.chunk;
    lim.act_bits = opt.act16 ? 16 : 8;

    size_t hot_bytes = 0, bulk_bytes = 0;
    itofs_arena_bytes(&s_model, &lim, &hot_bytes, &bulk_bytes);

    hot_mem = malloc(hot_bytes);   // itofs_init() aligns the arenas to 16 bytes itself
    bulk_mem = malloc(bulk_bytes);
    if (!hot_mem || !bulk_mem) {
        fprintf(stderr, "[-] Out of memory for engine arenas\n");
        goto cleanup;
    }

    err = itofs_init(&s_ctx, &s_model, &lim, hot_mem, hot_bytes, bulk_mem, bulk_bytes);
    if (err != 0) {
        fprintf(stderr, "[-] itofs_init failed: %s (%d)\n", itofs_strerror(err), err);
        goto cleanup;
    }

    err = itofs_begin(&s_ctx, tok_buf, token_count, style_idx, opt.seed);
    if (err < 0) {
        fprintf(stderr, "[-] itofs_begin failed: %s (%d)\n", itofs_strerror(err), err);
        goto cleanup;
    }

    // ---- Stream audio to WAV ----
    wav_file = fopen(opt.out_path, "wb");
    if (!wav_file) {
        perror("[-] Cannot create output file");
        goto cleanup;
    }

    uint32_t sample_rate = s_model.sr > 0 ? (uint32_t)s_model.sr : DEFAULT_SR;
    write_wav_header(wav_file, 0, sample_rate);   // Placeholder; patched once the length is known

    const int hop = s_model.hop > 0 ? s_model.hop : 1;
    const int pcm_cap = opt.chunk * hop;          // Samples per synthesis step
    pcm_buffer = malloc((size_t)pcm_cap * sizeof(int16_t));
    if (!pcm_buffer) {
        fprintf(stderr, "[-] Out of memory for PCM buffer\n");
        goto cleanup;
    }
    uint32_t total_data_bytes = 0;
    const uint32_t max_bytes = sample_rate * (uint32_t)sizeof(int16_t) * MAX_SECONDS;
    int got;

    printf("[*] Generating audio to %s (seed %u)...\n", opt.out_path, (unsigned)opt.seed);
    while ((got = itofs_next_chunk(&s_ctx, pcm_buffer, pcm_cap)) > 0) {
        size_t written = fwrite(pcm_buffer, sizeof(int16_t), (size_t)got, wav_file);
        total_data_bytes += (uint32_t)(written * sizeof(int16_t));
        if (written != (size_t)got) {
            fprintf(stderr, "[-] Write error (disk full?)\n");
            break;
        }
        if (total_data_bytes > max_bytes) {
            fprintf(stderr, "[!] Reached maximum length of %d s, output truncated\n", MAX_SECONDS);
            break;
        }
    }
    if (got < 0) {
        fprintf(stderr, "[-] Error during generation: %s (%d)\n", itofs_strerror(got), got);
        goto cleanup;
    }

    // Patch the header with the real data size
    if (fseek(wav_file, 0, SEEK_SET) != 0) {
        perror("[-] fseek failed");
        goto cleanup;
    }
    write_wav_header(wav_file, total_data_bytes, sample_rate);

    printf("[+] Done! Saved as '%s' (%u bytes)\n", opt.out_path, total_data_bytes);
    ret = 0;

cleanup:
    if (wav_file) fclose(wav_file);
    free(pcm_buffer);
    free(hot_mem);
    free(bulk_mem);
    model_file_close(&model);
    if (s_espeak_ready) espeak_Terminate();
    return ret;
}
#endif /* ITO_MANAGED_FRONTEND */
