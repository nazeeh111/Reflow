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
