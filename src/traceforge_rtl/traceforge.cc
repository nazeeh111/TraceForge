// SPDX-License-Identifier: MIT
// Native Yosys transaction. Lowering, search and every expensive check run in
// a separate process. The active design is untouched until a module is ready.
#include "kernel/yosys.h"
#include <cerrno>
#include <cstdlib>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>

#ifdef __APPLE__
#include <crt_externs.h>
#define TF_ENV (*_NSGetEnviron())
#else
extern char **environ;
#define TF_ENV environ
#endif

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct Scratch {
    std::string dir = make_temp_dir(get_base_tmpdir() + "/traceforge_XXXXXX");
    ~Scratch() { remove_directory(dir); }
};

static int invoke(std::vector<std::string> words)
{
    std::vector<char *> args;
    for (auto &s : words)
        args.push_back(const_cast<char *>(s.c_str()));
    args.push_back(nullptr);
    pid_t pid;
    if (posix_spawnp(&pid, args[0], nullptr, nullptr, args.data(), TF_ENV))
        return -1;
    int status;
    while (waitpid(pid, &status, 0) == -1)
        if (errno != EINTR)
            return -1;
    return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

static bool same_ports(RTLIL::Module *a, RTLIL::Module *b)
{
    if (a->name.str() != b->name.str() || a->ports.size() != b->ports.size())
        return false;
    for (size_t i = 0; i < a->ports.size(); ++i) {
        auto x = a->wire(a->ports[i]);
        auto y = b->wire(b->ports[i]);
        if (!x || !y || x->name.str() != y->name.str() || x->port_id != y->port_id ||
            x->width != y->width || x->is_signed != y->is_signed ||
            x->start_offset != y->start_offset || x->upto != y->upto ||
            x->port_input != y->port_input || x->port_output != y->port_output)
            return false;
    }
    return true;
}

struct TraceForgePass : public Pass {
    TraceForgePass() : Pass("traceforge", "Prove and route conditional arithmetic rewrites") {}

    void help() override
    {
        log("\n    traceforge [-mhz 50] [-seeds 19,7,43] [-tries 3] [-out directory]\n");
        log("               [-timeout seconds] [-python executable] [-inspect] [-readback] [-no-learned]\n               [-distill] [-reuse file]\n\n");
        log("Use a full selection after hierarchy -top. Accept only a smaller\n");
        log("registered HX8K implementation at the requested clock on every seed.\n");
        log("A missing proof, a tie or a tool failure leaves the module in place.\n");
        log("The default seed is 19. -out preserves the independently replayable job.\n");
        log("-inspect proves proposals without changing the module or routing.\n");
        log("-readback also proves the circuit extracted from each routed bitmap.\n");
        log("The helper is traceforge-rtl on PATH or <python> -m traceforge_rtl.\n");
        log("Read scratchpad traceforge.changed to see the result.\n\n");
    }

    void execute(std::vector<std::string> args, RTLIL::Design *design) override
    {
        design->scratchpad_set_bool("traceforge.changed", false);
        std::vector<std::string> helper = {"traceforge-rtl"};
        std::vector<std::string> opts;
        for (size_t i = 1; i < args.size(); i++) {
            auto flag = args[i];
            if (flag == "-inspect" || flag == "-readback" || flag == "-no-learned" || flag == "-distill") {
                opts.push_back("-" + flag);
                continue;
            }
            if (++i == args.size())
                log_cmd_error("Missing value for %s.\n", flag.c_str());
            if (flag == "-python")
                helper = {args[i], "-m", "traceforge_rtl"};
            else if (flag == "-out" || flag == "-seeds" || flag == "-mhz" ||
                     flag == "-tries" || flag == "-timeout" || flag == "-reuse")
                opts.push_back("-" + flag + "=" + args[i]);
            else
                log_cmd_error("Unknown traceforge option %s.\n", flag.c_str());
        }
        auto top = design->top_module();
        if (!top || !design->full_selection()) {
            log("TraceForge kept original. Run hierarchy -top and select the full design.\n");
            return;
        }
        Scratch scratch;
        std::string source = scratch.dir + "/source.il";
        std::string winner = scratch.dir + "/winner.il";
        std::string top_name = top->name.str();
        if (top_name.empty() || top_name.front() != '\\') {
            log("TraceForge kept original. A public top name is required.\n");
            return;
        }
        Pass::call(design, std::vector<std::string>{"write_rtlil", source});
        helper.insert(helper.end(), {"_pass", source, winner, "--top=" + top_name.substr(1)});
        helper.insert(helper.end(), opts.begin(), opts.end());
        int rc = invoke(helper);
        if (rc != 0 || access(winner.c_str(), R_OK) != 0) {
            log("TraceForge kept original (helper exit %d).\n", rc);
            return;
        }
        RTLIL::Design staging;
        Pass::call(&staging, std::vector<std::string>{"read_rtlil", winner});
        auto checked = staging.top_module();
        if (GetSize(staging.modules()) != 1 || !checked || !same_ports(top, checked)) {
            log("TraceForge kept original. Replacement interface mismatch.\n");
            return;
        }
        RTLIL::IdString name = top->name;
#if __has_include("kernel/twine.h")
        auto temporary = design->twines().add(std::string_view("$traceforge_pending"));
        if (design->module(temporary)) {
            log("TraceForge kept original. Reserved staging name in use.\n");
            return;
        }
        auto replacement = checked->clone(design, temporary);
#else
        auto replacement = checked->clone();
        replacement->name = RTLIL::IdString("$traceforge_pending");
        if (design->module(replacement->name)) {
            delete replacement;
            log("TraceForge kept original. Reserved staging name in use.\n");
            return;
        }
        design->add(replacement);
#endif
        design->remove(top);
        design->rename(replacement, name);
        design->scratchpad_set_bool("traceforge.changed", true);
        log("TraceForge installed verified, routed top %s.\n", top_name.c_str());
    }
} TraceForgePass;

PRIVATE_NAMESPACE_END
