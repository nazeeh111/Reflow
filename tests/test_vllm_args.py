"""Check the mapping from the experiment grid to launch arguments, without launching."""
import json
from pathlib import Path
from types import SimpleNamespace as Obj
import unittest

from tools import verify_vllm_args as v


class LaunchArguments(unittest.TestCase):
    def test_actual_cpu_parser_and_both_controls(self):
        import copy
        f=v.r.control.OBSERVED.with_name("vllm-arguments.json")
        self.assertEqual(v.digest(f),"2c4a5cefdcbd481ed639b0f4d71345c9f1ccef331100d5777e6dae493e3cddfa")
        source=v.r.strict_json(f.read_bytes())
        self.assertEqual((source["run"],source["job"],source["outcome"]),(49284105347,151634164057,"success"))
        revision="133b1c79e58572d3790b82708383405f9d0fee8e"
        rows=source["observations"]
        self.assertEqual(v.recount(rows,revision),dict(matched=48,loader_executed=False,inference=False,gpu_measured=False))
        for change in (lambda a:a.pop(9),lambda a:a[0].update(gpu_measured=0),
                       lambda a:a[1].update(kv_override=1<<30),lambda a:a[1].update(no_tool_parser_rejected=False),
                       lambda a:a[16]["parsed"].update(trust_remote_code=True),
                       lambda a:a[47]["parsed"].update(sizes=[5]),lambda a:a[4].update(a[5]),
                       lambda a:a[-1].update(matched=47)):
            changed=copy.deepcopy(rows)
            change(changed)
            with self.assertRaises(ValueError):
                v.recount(changed,revision)

    def test_every_argument_projection_is_disjoint_and_tied_to_the_generated_command(self):
        args=Obj(weights=Path("model.gguf"),tokenizer=Path("tokenizer"),projector=Path("vision.gguf"),
                 context=4096,trial_dir=Path("trial"))
        seen=set()
        for arm in v.arms():
            cmd=v.nvidia.command(arm,args,v.PORT)
            def field(name):
                self.assertEqual(cmd.count("--"+name),1)
                return cmd[cmd.index("--"+name)+1]
            graph=json.loads(field("compilation-config")) if "--compilation-config" in cmd else {}
            self.assertNotIn("--trust-remote-code",cmd)
            self.assertEqual(cmd[:3],[v.sys.executable,"-m","vllm.entrypoints.launchers.api_server.entry"])
            self.assertEqual(int("--enable-prefix-caching" in cmd)+int("--no-enable-prefix-caching" in cmd),1)
            front=Obj(host=field("host"),port=int(field("port")),chat_template=field("chat-template"),
                      enable_prompt_tokens_details="--enable-prompt-tokens-details" in cmd,
                      enable_auto_tool_choice="--enable-auto-tool-choice" in cmd,tool_call_parser=field("tool-call-parser"))
            engine=Obj(model=field("model"),tokenizer=field("tokenizer"),hf_config_path=field("hf-config-path"),
                       trust_remote_code=False,model_loader_extra_config=json.loads(field("model-loader-extra-config")),
                       language_model_only="--language-model-only" in cmd,served_model_name=[field("served-model-name")],
                       seed=int(field("seed")),dtype=field("dtype"),kv_cache_dtype=field("kv-cache-dtype"),
                       generation_config=field("generation-config"),kv_cache_memory_bytes=int(field("kv-cache-memory-bytes")),
                       max_num_batched_tokens=int(field("max-num-batched-tokens")),max_num_seqs=int(field("max-num-seqs")),
                       max_model_len=int(field("max-model-len")),enable_chunked_prefill="--enable-chunked-prefill" in cmd,
                       enforce_eager="--enforce-eager" in cmd,enable_prefix_caching="--enable-prefix-caching" in cmd,
                       compilation_config=Obj(cudagraph_mode=graph.get("cudagraph_mode"),
                                              cudagraph_capture_sizes=graph.get("cudagraph_capture_sizes")))
            row=v.capture(args,front,engine)
            self.assertEqual(row,v.expected(arm))
            seen.add(v.identity(row))
            engine.kv_cache_memory_bytes+=1
            self.assertNotEqual(v.capture(args,front,engine),v.expected(arm))
        self.assertEqual(len(seen),48)
