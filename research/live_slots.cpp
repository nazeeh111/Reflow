// Two independent streaming readers over one real llama.cpp server context.
// The server loop owns inference state. The command thread only owns its readers.
#include "arg.h"
#include "common.h"
#include "llama.h"
#include "server-context.h"
#include "server-stream.h"

#include <array>
#include <atomic>
#include <functional>
#include <iostream>
#include <stdexcept>
#include <string>
#include <thread>

struct channel {
    std::atomic<bool> stopped{false};
    const std::function<bool()> stop = [this]() { return stopped.load(); };
    server_http_req request{{}, {}, "", "", "", {}, stop};
    server_http_res_ptr response;

    void open(server_routes & routes, const std::string & path) {
        if (response || !std::getline(std::cin, request.body)) {
            throw std::runtime_error("reader already in use or missing input");
        }
        stopped.store(false);
        request.path = path;
        if (path == "/v1/chat/completions") {
            response = routes.post_chat_completions(request);
        } else if (path == "/v1/responses") {
            response = routes.post_responses_oai(request);
        } else if (path == "/v1/messages") {
            response = routes.post_anthropic_messages(request);
        } else {
            throw std::runtime_error("unknown route");
        }
        if (!response || response->status != 200 || !response->is_stream()) {
            throw std::runtime_error("no successful stream");
        }
    }

    void step(int id, bool cancel) {
        if (!response) {
            throw std::runtime_error("no active reader");
        }
        std::string chunk;
        stopped.store(cancel);
        const bool more = !cancel && response->next(chunk);
        if (!more) {
            response->on_complete();
            response.reset();
        }
        const char * state = cancel ? "CLOSED" : more ? "NEXT" : "END";
        std::cout << id << ' ' << state << ' ' << chunk.size() << '\n' << chunk << std::flush;
    }
};

static void drive(server_routes & routes) {
    std::array<channel, 2> readers;
    std::cout << "READY" << std::endl;
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.size() < 3 || line[1] != ' ' || (line[0] != '0' && line[0] != '1')) {
            throw std::runtime_error("invalid command");
        }
        const int index = line[0] - '0';
        const auto action = line.substr(2);
        auto & reader = readers[index];
        if (action != "next" && action != "cancel") {
            reader.open(routes, action);
        }
        reader.step(index, action == "cancel");
    }
    if (readers[0].response || readers[1].response) {
        throw std::runtime_error("incomplete stream");
    }
}

static int run(common_params & params) {
    server_context context;
    server_routes routes(params, context);
    if (!context.load_model(params)) {
        return 2;
    }
    routes.update_meta(context);
    int status = 0;
    std::thread client([&]() {
        try {
            drive(routes);
        } catch (const std::exception &) {
            std::cout << "FAILED" << std::endl;
            status = 3;
        }
        context.terminate();
    });
    context.start_loop();
    client.join();
    return status;
}

int main(int argc, char ** argv) {
    common_init();
    common_params params;
    if (!common_params_parse(argc, argv, params, LLAMA_EXAMPLE_SERVER) || !params.offline ||
        params.n_gpu_layers != 0 || params.n_parallel != 2 || params.n_ctx != 8192) {
        return 4;
    }
    llama_backend_init();
    llama_numa_init(params.numa);
    server_stream_session_manager_start();
    const int result = run(params);
    server_stream_session_manager_stop();
    llama_backend_free();
    return result;
}
