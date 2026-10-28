#define _CRT_SECURE_NO_WARNINGS
#define main itofs_runner_unused_main
#include "main.c"
#undef main

#ifdef _WIN32
#define ITO_API __declspec(dllexport)
#else
#define ITO_API
#endif

typedef struct {
    model_file_t model_file;
    itofs_model_t model;
    itofs_ctx_t context;
    void *hot_memory;
    void *bulk_memory;
    int16_t *pcm;
    int pcm_capacity;
} ito_handle_t;

static char s_espeak_parent_storage[4096] = ".";

ITO_API void ito_set_espeak_data_parent(const char *path) {
    const char *source = (path && *path) ? path : ".";
    strncpy(s_espeak_parent_storage, source, sizeof(s_espeak_parent_storage) - 1);
    s_espeak_parent_storage[sizeof(s_espeak_parent_storage) - 1] = '\0';
    s_espeak_data_parent = s_espeak_parent_storage;
}

ITO_API void *ito_create(const char *model_path, int chunk_frames, int activation_bits) {
    ito_handle_t *handle = (ito_handle_t *)calloc(1, sizeof(*handle));
    if (!handle) return NULL;
    build_symbol_table();
    if (model_file_open(model_path, &handle->model_file) != 0) goto failed;
    if (itofs_model_init(&handle->model, handle->model_file.data, handle->model_file.size) != 0) goto failed;
    itofs_limits_t limits;
    memset(&limits, 0, sizeof(limits));
    limits.max_tokens = MAX_TOKENS;
    limits.chunk_frames = chunk_frames > 0 ? chunk_frames : DEFAULT_CHUNK;
    limits.act_bits = activation_bits == 16 ? 16 : 8;
    size_t hot_bytes = 0, bulk_bytes = 0;
    itofs_arena_bytes(&handle->model, &limits, &hot_bytes, &bulk_bytes);
    handle->hot_memory = malloc(hot_bytes);
    handle->bulk_memory = malloc(bulk_bytes);
    if (!handle->hot_memory || !handle->bulk_memory) goto failed;
    if (itofs_init(&handle->context, &handle->model, &limits,
            handle->hot_memory, hot_bytes, handle->bulk_memory, bulk_bytes) != 0) goto failed;
    handle->pcm_capacity = limits.chunk_frames * (handle->model.hop > 0 ? handle->model.hop : 1);
    handle->pcm = (int16_t *)malloc((size_t)handle->pcm_capacity * sizeof(int16_t));
    if (!handle->pcm) goto failed;
    return handle;
failed:
    if (handle) {
        free(handle->pcm);
        free(handle->hot_memory);
        free(handle->bulk_memory);
        model_file_close(&handle->model_file);
        free(handle);
    }
    return NULL;
}

ITO_API void ito_destroy(void *opaque) {
    ito_handle_t *handle = (ito_handle_t *)opaque;
    if (!handle) return;
    free(handle->pcm);
    free(handle->hot_memory);
    free(handle->bulk_memory);
    model_file_close(&handle->model_file);
    free(handle);
}

ITO_API int ito_sample_rate(void *opaque) {
    ito_handle_t *handle = (ito_handle_t *)opaque;
    return handle && handle->model.sr > 0 ? handle->model.sr : DEFAULT_SR;
}

ITO_API int ito_begin_text(void *opaque, const char *text, uint32_t seed) {
    ito_handle_t *handle = (ito_handle_t *)opaque;
    int tokens[MAX_TOKENS];
    if (!handle || !text) return -1;
    int count = text_to_tokens_espeak(text, tokens, MAX_TOKENS, 1);
    if (count <= 0 || count > MAX_TOKENS) return -2;
    return itofs_begin(&handle->context, tokens, count, 0, seed);
}

ITO_API int ito_next_chunk(void *opaque, const int16_t **samples) {
    ito_handle_t *handle = (ito_handle_t *)opaque;
    if (!handle || !samples) return -1;
    int count = itofs_next_chunk(&handle->context, handle->pcm, handle->pcm_capacity);
    *samples = count > 0 ? handle->pcm : NULL;
    return count;
}
