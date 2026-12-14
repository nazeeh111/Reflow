"""CPU-only vLLM comparator checks. No installed framework or model is needed."""
import copy
import unittest

from tools import renderer_lock as resolver


class WheelPlan(unittest.TestCase):
    @staticmethod
    def example():
        def row(name, url, version="1", sha="a"*64):
            return {"metadata": {"name": name, "version": version},
                    "download_info": {"url": url, "archive_info": {"hashes": {"sha256": sha}}}}
        wheel, digest = resolver.WHEELS["vllm"]
        return {"install": [row("vllm", wheel, "0.31.0+cpu", digest),
                            row("torch", "https://download.pytorch.org/whl/cpu/torch.whl", "2.13.0+cpu"),
                            row("tokenizers", "https://files.pythonhosted.org/tokenizers.whl"),
                            row("transformers", "https://files.pythonhosted.org/transformers.whl")]}

    def test_only_approved_cpu_wheels(self):
        data = self.example()
        self.assertTrue(all(" --hash=sha256:" in line for line in resolver.lock(data)))
        for i, key, val in [(0, "url", "https://github.com/unrelated.whl"),
                            (1, "url", "https://download.pytorch.org/whl/cu130/torch.whl"),
                            (2, "url", "https://files.pythonhosted.org/tokenizers.tar.gz"),
                            (3, "url", "https://example.org/changed.whl")]:
            altered = copy.deepcopy(data)
            altered["install"][i]["download_info"][key] = val
            with self.assertRaises(ValueError):
                resolver.lock(altered)
        for i, key, val in [(1, "version", "2.13.0"), (2, "name", "nvidia-cublas"), (3, "name", "torch")]:
            altered = copy.deepcopy(data)
            altered["install"][i]["metadata"][key] = val
            with self.assertRaises(ValueError):
                resolver.lock(altered)
        data["install"][0]["download_info"]["archive_info"]["hashes"]["sha256"] = "0"*64
        with self.assertRaises(ValueError):
            resolver.lock(data)

    def test_missing_index_hash_needs_exact_download(self):
        from unittest.mock import patch
        data = self.example()
        del data["install"][0]["download_info"]["archive_info"]["hashes"]
        url, expected = resolver.WHEELS["vllm"]
        with patch.object(resolver, "fetched_hash", return_value=expected) as fetch:
            self.assertIn(expected, resolver.lock(data)[-1])
            fetch.assert_called_once_with(url)
        with patch.object(resolver, "fetched_hash", return_value="e"*64):
            with self.assertRaises(ValueError):
                resolver.lock(data)
        data["install"][0]["download_info"]["url"] = "https://example.org/wrong.whl"
        with patch.object(resolver, "fetched_hash") as fetch:
            with self.assertRaises(ValueError):
                resolver.lock(data)
            fetch.assert_not_called()

    def test_require_all_four_cpu_distributions_before_pypi_resolution(self):
        rows=[]
        for name in sorted(resolver.TORCH):
            row=copy.deepcopy(self.example()["install"][1])
            row["metadata"]["name"]=name
            row["download_info"]["url"]=row["download_info"]["url"].replace("torch.whl",name+".whl")
            rows.append(row)
        self.assertEqual(len(resolver.torch_wheels({"install":rows})),4)
        for invalid in (rows[:3], rows+rows[:1], rows+self.example()["install"][2:]):
            with self.assertRaises(ValueError):
                resolver.torch_wheels({"install":invalid})


class ServerInput(unittest.TestCase):
    def test_recorded_rendering_across_the_full_input_domain(self):
        from tools import renderer_coverage as c
        f=c.r.control.OBSERVED.with_name("renderer-coverage.json")
        self.assertEqual(c.digest(f),"48c89ee52bbe9c6703bda5b2037fcb02d00a1fb769a3f34cc0a4d729a26c947b")
        record=c.r.strict_json(f.read_bytes())
        self.assertEqual((record["run"],record["job"],record["outcome"]),(49270786539,151588277299,"success"))
        revision="68d6a702d137a668614961f93dafc798003caa54"
        source=record["observations"]
        counts=c.recount(source,revision)
        self.assertEqual(counts["matched"],counts["tested"])
        self.assertEqual((sum(counts["tested"].values()),counts["prior_confirmed"]),(329,8))
        self.assertEqual(counts["counts"],{"long-text":[289,290],"short-text":[25,26],"schema":[289,289],
                            "tools":[302,302],"prefill":[2122,2122],"follow":[130,130],"decode":[125,125]})
        for change in (lambda r:r.pop(50), lambda r:r[0].update(inference=True),
                       lambda r:r[1].update(index=False), lambda r:r[150].update(body="0"*64),
                       lambda r:r[8].update(vllm="1"*64),lambda r:r[320].update(count=4096),
                       lambda r:r[200].update(omitted=["seed"]),lambda r:r[15]["decoding"].update(seed=4),
                       lambda r:r[-1].update(passed=False)):
            rows=copy.deepcopy(source)
            change(rows)
            with self.assertRaises(ValueError):
                c.recount(rows,revision)

    def test_preprocessor_does_not_load_model_or_user_plugins(self):
        from tools import renderer as m
        cmd=m.command(8221,None)
        self.assertEqual(cmd[2],"vllm.entrypoints.launchers.render.entry")
        self.assertNotIn("--trust-remote-code",cmd)
        self.assertNotIn("--chat-template",cmd)
        self.assertEqual(cmd[cmd.index("--model")+1],str(m.SOURCE))
        self.assertEqual(cmd[cmd.index("--host")+1],"127.0.0.1")
        self.assertEqual(m.command(8221,"custom.jinja"),cmd+["--chat-template","custom.jinja"])
        self.assertEqual(m.FILES["vllm/entrypoints/launchers/api_server/entry.py"],
                         m.gpu_inputs.SOURCES["vllm/entrypoints/launchers/api_server/entry.py"])

    def test_identities_include_every_token_and_decoding_controls(self):
        from tools import renderer as m
        jobs=m.gpu_trace(m.native.SEED,4)
        native=m.control.controls()
        entry=dict(native[2],native_ids=m.identity([1,2]))
        params=dict(max_tokens=96,seed=11,temperature=0.0,top_p=1.0)
        data=dict(model="fixed",stream=True,token_ids=[1,2],sampling_params=params)
        def attempt(result,code=200):
            from types import SimpleNamespace
            return m.compare("instruction",jobs[2],entry,code,result,
                             parser=lambda r:SimpleNamespace(**r["sampling_params"]))
        row=attempt(data)
        self.assertTrue(row["match"] and row["decoding_match"])
        self.assertFalse(row["publisher"])
        self.assertFalse(attempt(dict(data,token_ids=[1,3]))["match"])
        self.assertFalse(attempt(dict(data,sampling_params=dict(params,seed=12)))["decoding_match"])
        self.assertFalse(attempt(dict(data,sampling_params=dict(params,temperature=False)))["decoding_match"])
        self.assertFalse(attempt({},400)["match"])
        for value in ([], [False], [2**31], ["1"], [-1], [1]*4097):
            with self.assertRaises(ValueError):
                attempt(dict(data,token_ids=value))
        with self.assertRaises(ValueError):
            m.compare("instruction",jobs[6],entry,200,data)

    def test_only_a_compatible_default_may_be_omitted(self):
        from types import SimpleNamespace
        from tools import renderer as m
        raw=dict(temperature=0,seed=11,max_tokens=96)
        wanted=dict(raw,top_p=1.)
        parsed=SimpleNamespace(**wanted)
        def check(param,actual=parsed):
            return m.decoding_check(param,actual,wanted)["decoding_match"]
        self.assertTrue(check(raw))
        self.assertFalse(check(dict(raw,top_p=None)))
        self.assertFalse(check(dict(raw,top_p=.4)))
        self.assertFalse(check(dict(raw,top_p=True)))
        self.assertFalse(check({k:v for k,v in raw.items() if k!="seed"}))
        self.assertFalse(check(raw,SimpleNamespace(**raw,top_p=.875)))

    def test_original_renderer_run_recorded_a_failed_decoding_gate(self):
        from tools import renderer as m
        evidence=m.strict_json(m.control.OBSERVED.with_name("renderer-first.json").read_bytes())
        self.assertEqual((evidence["run"],evidence["job"],evidence["outcome"]),(49267183799,151575867354,"failure"))
        head,*rows,end=evidence["observations"]
        self.assertEqual(end,dict(verified_end=True,passed=False))
        self.assertEqual(len(rows),16)
        self.assertEqual(head["wheels"],m.digest(m.LOCK))
        self.assertEqual(head["sources"],m.identity(m.FILES))
        self.assertFalse(head["inference"] or head["gpu_measured"])
        refs=m.control.controls()
        for n,r in enumerate(rows):
            ref=refs[n%8]
            self.assertEqual(r["body"],ref["body"])
            self.assertEqual((r["status"],r["index"]),(200,n%8))
            self.assertEqual(r["variant"],"original" if n<8 else "instruction")
            self.assertEqual(r["ids"],ref["reference_ids" if n<8 else "native_ids"])
            self.assertEqual(r["match"],n not in (2,6))
            self.assertEqual(r["decoding"],dict(temperature=0.,top_p=None,max_tokens=96,seed=11))
            self.assertFalse(r["decoding_match"])

    def test_both_real_http_runs_preserve_the_initial_token_sequences(self):
        from tools import renderer as m
        path=m.control.OBSERVED
        prior=m.strict_json(path.with_name("renderer-first.json").read_bytes())
        stored=m.strict_json(path.with_name("renderer.json").read_bytes())
        self.assertEqual((stored["run"],stored["job"],stored["outcome"]),(49268933669,151581858005,"success"))
        head,*rows,end=stored["observations"]
        self.assertEqual(head,dict(prior["observations"][0],revision="39e7fe4992ba255adc2bef3d5b70782836b6d799",
                                   parser=m.identity(m.PARSER)))
        self.assertEqual(end,dict(verified_end=True,passed=True))
        native=m.control.controls()
        self.assertEqual(len(rows),18)
        for n,(a,b) in enumerate(zip(prior["observations"][1:-1],
                                     (r for r in rows if "index" in r),strict=True)):
            self.assertEqual(b,dict(a,omitted=["top_p"],decoding_match=True,decoding=dict(a["decoding"],top_p=1.)))
            if n>=8:
                self.assertEqual(b["ids"],native[n%8]["native_ids"])
        body=dict(m.gpu_trace(m.native.SEED,4)[0]["body"],temperature=.5,top_p=.875)
        for i,variant in ((8,"original"),(17,"instruction")):
            self.assertEqual(rows[i],dict(nondefault=variant,body=m.identity(body),ids=native[0]["native_ids"],
                            decoding=dict(temperature=.5,seed=11,top_p=.875,max_tokens=96),omitted=[],decoding_match=True))

    def test_refuse_template_drift_and_destination_reuse(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from tools import renderer as m
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            source=root/"chat_template.jinja"
            source.write_bytes(b"test")
            target=root/"matched.jinja"
            with self.assertRaisesRegex(ValueError,"publisher"):
                m.gpu_inputs.write_template(root,target)
            with patch.object(m.gpu_inputs,"PUBLISHER_TEMPLATE",m.digest(source)):
                with self.assertRaisesRegex(ValueError,"comparator"):
                    m.gpu_inputs.write_template(root,target)
                self.assertFalse(target.exists())
                target.write_bytes(m.control.trial_template("test").encode())
                with patch.object(m.gpu_inputs,"MATCHED_TEMPLATE",m.digest(target)),self.assertRaises(FileExistsError):
                    m.gpu_inputs.write_template(root,target)

    def test_formatted_bodies_span_every_sampled_shape_and_integrity_probe(self):
        from collections import Counter
        from tools import renderer_coverage as c
        cases=c.domain()
        self.assertEqual(Counter(k for k,_ in cases),{"schema":80,"tools":80,"long-text":80,
                         "short-text":80,"follow":3,"prefill":3,"decode":3})
        keys={c.identity(b) for _,b in cases}
        for slots in (2,4,8):
            for seed in (0,100,101,2**63-1):
                self.assertTrue(all(c.identity(t["body"]) in keys for t in c.gpu_trace(seed,slots)))
        for k,b in cases:
            self.assertEqual([m["role"] for m in b["messages"]],["user"])
            if k=="tools":
                self.assertEqual(b["tool_choice"],"required")
                self.assertTrue(b.get("parallel_tool_calls",True))
