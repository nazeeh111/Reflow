// Offline measurement instrument for the pinned llama.cpp CPU fallback.
// No HTTP server, templates or network. A completed process() is the only
// boundary where a sequence may be reused or cancelled.
#include "llama.h"
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
#ifndef _WIN32
#include <sys/resource.h>
#endif

static uint64_t peak_rss() {
#ifndef _WIN32
    struct rusage usage{};
    if (getrusage(RUSAGE_SELF, &usage) == 0) {
#ifdef __APPLE__
        return usage.ru_maxrss;
#else
        return uint64_t(usage.ru_maxrss) * 1024;
#endif
    }
#endif
    return 0; // unavailable, never a passing measurement
}

using Tokens = std::vector<llama_token>;
using Clock = std::chrono::steady_clock;
static void check(bool good, const char *msg) {
    if (!good) throw std::runtime_error(msg);
}
static std::string hex(const char *buf, int n) {
    static const char *d = "0123456789abcdef";
    std::string s;
    for (int i = 0; i < n; ++i) {
        unsigned char v = buf[i];
        s += d[v >> 4];
        s += d[v & 15];
    }
    return s;
}
struct Slot {
    Tokens committed, pending;
    bool live = false;
};
static void quiet(ggml_log_level level, const char *s, void *) {
    if (level >= GGML_LOG_LEVEL_WARN) std::fputs(s, stderr);
}
static int run(int argc, char **argv) {
    check(argc == 6, "usage: cpu-probe MODEL DECODE_THREADS PREFILL_THREADS SLOTS BACKEND_DIR");
    int decode = std::stoi(argv[2]), prefill = std::stoi(argv[3]), width = std::stoi(argv[4]);
    check(width > 0 && width <= 8 && decode > 0 && prefill > 0 && prefill <= 64 && decode <= 64, "bounds");
    llama_log_set(quiet, nullptr);
    if (std::string(argv[5]) != "-") ggml_backend_load_all_from_path(argv[5]);
    llama_backend_init();
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    auto *model = llama_model_load_from_file(argv[1], mp);
    check(model, "load");
    auto *vocab = llama_model_get_vocab(model);
    int nv = llama_vocab_n_tokens(vocab);
    auto params = llama_context_default_params();
    constexpr int max_context = 512;
    params.n_ctx = params.n_batch = max_context * width;
    params.n_ubatch = 512;
    params.n_seq_max = width;
    params.n_threads = decode;
    params.n_threads_batch = prefill;
    params.no_perf = false;
    params.offload_kqv = false;
    auto *ctx = llama_init_from_model(model, params);
    check(ctx, "context");
    auto *batch = llama_batch_ext_init(ctx);
    check(batch, "batch");
    auto memory = llama_get_memory(ctx);
    std::vector<Slot> slots(width);
    std::cout << "{\"ready\":true,\"slots\":" << width << ",\"loaded_hex\":[";
#ifdef __APPLE__
    bool first_image = true;
    for (uint32_t idx = 0; idx < _dyld_image_count(); ++idx) {
        const char *path = _dyld_get_image_name(idx);
        if (!path || (!std::strstr(path, "/libggml") && !std::strstr(path, "/libllama"))) continue;
        if (!first_image) std::cout << ',';
        first_image = false;
        std::cout << "\"" << hex(path, std::strlen(path)) << "\"";
    }
#endif
    std::cout << "]}" << std::endl;
    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream in(line);
        std::string op;
        int id;
        in >> op;
        if (op == "quit") break;
        if (op == "step") {
            int quantum = 0;
            in >> quantum;
            check(quantum >= 1 && quantum <= max_context, "invalid quantum");
            llama_batch_ext_clear(batch);
            std::vector<int> rows(width, -1), used(width);
            int total = 0;
            for (int i = 0; i < width; ++i) {
                auto &s = slots[i];
                if (!s.live) continue;
                int n = std::min<int>(quantum, s.pending.size());
                check(n && s.committed.size() + n <= max_context, "context limit");
                for (int j = 0; j < n; ++j) {
                    int row = llama_batch_ext_add_token(batch, i, s.pending[j]);
                    llama_pos pos = llama_pos(s.committed.size() + j);
                    check(row >= 0 && llama_batch_ext_set_pos(batch, row, &pos), "batch index");
                    if (j + 1 == int(s.pending.size())) {
                        check(llama_batch_ext_set_output_logits(batch, row, true), "set logits");
                        rows[i] = row;
                    }
                }
                total += n;
                used[i] = n;
            }
            check(total > 0, "no live work");
            auto start = Clock::now();
            check(llama_process(ctx, LLAMA_PROCESS_TYPE_DECODE, batch) == 0, "decode failed, drop context");
            llama_synchronize(ctx);
            double ms = std::chrono::duration<double,std::milli>(Clock::now() - start).count();
            std::cout << "{\"process_ms\":" << ms << ",\"tokens\":" << total << ",\"results\":[";
            bool first = true;
            for (int i = 0; i < width; ++i) {
                auto &s = slots[i];
                if (!s.live) continue;
                s.committed.insert(s.committed.end(), s.pending.begin(), s.pending.begin() + used[i]);
                s.pending.erase(s.pending.begin(), s.pending.begin() + used[i]);
                if (rows[i] < 0) continue;
                const float *values = llama_get_logits_ith(ctx, rows[i]);
                check(values, "missing logits");
                int best = 0;
                uint64_t bits = 14695981039346656037ULL;
                for (int j = 0; j < nv; ++j) {
                    check(std::isfinite(values[j]), "non-finite logit, drop context");
                    if (values[j] > values[best]) best = j;
                    uint32_t word;
                    std::memcpy(&word, &values[j], sizeof word);
                    bits = (bits ^ word) * 1099511628211ULL;
                }
                char buf[4096];
                int len = llama_token_to_piece(vocab, best, buf, sizeof buf, 0, true);
                check(len >= 0, "token length");
                if (!first) std::cout << ',';
                first = false;
                std::cout << "{\"slot\":" << i << ",\"token\":" << best << ",\"bytes\":\""
                          << hex(buf, len) << "\",\"logit\":" << std::setprecision(9) << values[best]
                          << ",\"fingerprint\":\"" << std::hex << bits << std::dec
                          << "\",\"eog\":" << (llama_vocab_is_eog(vocab, best) ? "true" : "false") << "}";
                s.pending.push_back(best);
            }
            std::cout << "],\"rss_bytes\":" << peak_rss() << "}" << std::endl;
            continue;
        }
        check(bool(in >> id) && id >= 0 && id < width, "slot");
        auto &slot = slots[id];
        if (op == "cancel" || op == "finish") {
            check(slot.live, "inactive slot");
            const int before = llama_memory_seq_pos_max(memory, id) + 1;
            check(before == int(slot.committed.size()), "unexpected KV boundary");
            slot.live = false;
            slot.pending.clear();
            if (op == "cancel") {
                check(llama_memory_seq_rm(memory, id, -1, -1), "cancel");
                check(llama_memory_seq_pos_max(memory, id) == -1, "cancel left KV");
                slot.committed.clear();
            }
            std::cout << "{\"retained\":" << slot.committed.size() << ",\"kv_before\":" << before << "}" << std::endl;
            continue;
        }
        int cache;
        check(op == "begin" && !slot.live && bool(in >> cache), "invalid admission");
        std::string prompt;
        check(bool(in >> prompt) && prompt.size() % 2 == 0 && prompt.size() <= 32768, "prompt");
        std::string text;
        for (size_t k = 0; k < prompt.size(); k += 2)
            text += static_cast<char>(std::stoi(prompt.substr(k,2), nullptr, 16));
        Tokens tokens(max_context);
        int n = llama_tokenize(vocab, text.data(), text.size(), tokens.data(), max_context, true, true);
        check(n > 0 && n < max_context, "prompt limit");
        tokens.resize(n);
        int keep = 0;
        // A prefix hit must replay at least the last prompt token for logits.
        while (cache && keep + 1 < n && keep < int(slot.committed.size()) &&
               slot.committed[keep] == tokens[keep]) ++keep;
        if (!llama_memory_seq_rm(memory, id, keep, -1) || llama_memory_seq_pos_max(memory, id) != keep - 1) {
            check(llama_memory_seq_rm(memory, id, -1, -1), "reset");
            keep = 0;
        }
        slot.committed.resize(keep);
        slot.pending.assign(tokens.begin() + keep, tokens.end());
        slot.live = true;
        std::cout << "{\"prompt\":" << n << ",\"hit\":" << keep << "}" << std::endl;
    }
    llama_batch_ext_free(batch);
    llama_free(ctx);
    llama_model_free(model);
    llama_backend_free();
    return 0;
}
int main(int argc, char **argv) {
    try { return run(argc, argv); }
    catch (const std::exception &e) { std::cerr << e.what() << "\n"; return 1; }
}
