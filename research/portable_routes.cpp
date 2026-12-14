// Local test for the patched llama.cpp handlers on hosts without a listener.
// Send one synthetic request at a time. No HTTP server or external calls.
#include "arg.h"
#include "common.h"
#include "llama.h"
#include "server-context.h"
#include "server-stream.h"

#include <atomic>
#include <cstdio>
#include <functional>
#include <iostream>
#include <stdexcept>
#include <string>
#include <thread>

static void respond(server_routes & routes, const std::string & path, const std::string & body) {
    std::atomic<bool> interrupted{false};
    const std::function<bool()> stop = [&]() { return interrupted.load(); };
    server_http_req req{{}, {}, path, "", body, {}, stop};
    server_http_res_ptr result;
    if (path == "/v1/chat/completions") {
        result = routes.post_chat_completions(req);
    } else if (path == "/v1/responses") {
        result = routes.post_responses_oai(req);
    } else if (path == "/v1/messages") {
        result = routes.post_anthropic_messages(req);
    } else {
        throw std::invalid_argument("unsupported fixture");
    }
    if (result->is_stream()) {
        for (;;) {
            std::string chunk;
            const bool more = result->next(chunk);
            std::cout << "CHUNK " << result->status << " " << more << " " << chunk.size() << "\n"
                      << chunk << std::flush;
            if (!more) {
                break;
            }
            std::string command;
            if (!std::getline(std::cin, command) || command != "next") {
                interrupted.store(true);
                break;
            }
        }
    } else {
        std::cout << "NONSTREAM " << result->status << "\n";
    }
    result->on_complete();
    result.reset();
    std::cout << (interrupted.load() ? "CLOSED" : "END") << std::endl;
}

static int exercise(common_params & params) {
    server_context context;
    server_routes routes(params, context);
    if (!context.load_model(params)) {
        return 2;
    }
    routes.update_meta(context);
    int exit_code = 0;
    std::thread client([&]() {
        std::cout << "READY" << std::endl;
        std::string path, body;
        try {
            while (std::getline(std::cin, path) && std::getline(std::cin, body)) {
                respond(routes, path, body);
            }
        } catch (const std::exception &) {
            std::cout << "FAILED" << std::endl;
            exit_code = 3;
        }
        context.terminate();
    });
    context.start_loop();
    client.join();
    return exit_code;
}

int main(int argc, char ** argv) {
    common_init();
    common_params params;
    if (!common_params_parse(argc, argv, params, LLAMA_EXAMPLE_SERVER)) {
        return 1;
    }
    if (!params.offline || params.n_gpu_layers != 0 || params.n_parallel != 2 || params.n_ctx != 8192) {
        return 4;
    }
    llama_backend_init();
    llama_numa_init(params.numa);
    server_stream_session_manager_start();
    const int result = exercise(params);
    server_stream_session_manager_stop();
    llama_backend_free();
    return result;
}
