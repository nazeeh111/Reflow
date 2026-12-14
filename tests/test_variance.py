from pathlib import Path
import tempfile
import unittest

from research import variance as v


class VarianceDiagnostic(unittest.TestCase):
    def test_compare_full_manifest_even_for_empty_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=root/"record"
            data.write_bytes(b"a")
            original=v.entries(root)
            self.assertEqual(v.manifest(original),v.snapshot(root))
            (root/".lock").touch()
            locks=root/".locks"
            locks.mkdir()
            (locks/"private").touch()
            data.write_bytes(b"b")
            delta=v.changes(original,v.entries(root))
            self.assertEqual(delta["full"],v.snapshot(root))
            self.assertEqual([e["kind"] for e in delta["changes"]],["store-lock","record-lock","other"])
            self.assertNotIn("private",str(delta))
            self.assertEqual(delta["changes"][0]["after"],(0,v.EMPTY))
            self.assertNotEqual(delta["changes"][-1]["before"],delta["changes"][-1]["after"])

    def test_exact_failed_draw_alone_and_in_original_mix(self):
        work=v.replay_cases()
        self.assertEqual(len(work),8)
        self.assertTrue(work[0]["body"]["messages"][0]["content"].endswith("68 + 3."))
        self.assertEqual(work[0]["expected"],71)
        order=list(v.schedule())
        self.assertEqual(len(order),18)
        self.assertEqual(sum(2*(8 if m else 1) for _,m,_ in order),162)
        self.assertEqual(set(order),{(i,flag,mode) for i in range(3) for flag in (False,True) for mode in v.s.MODES})

    def test_empty_file_is_charged_in_manifest_even_at_constant_bytes(self):
        import copy
        a={"store/item":(12,"5"*64)}
        b=dict(a)
        b["store/.lock"]=(0,v.EMPTY)
        initial=v.manifest(a)
        delta=v.changes(a,b)
        v.reconcile(initial,delta)
        for defect in ("claimed zero","unidentified bytes","missing","unexplained file"):
            wrong=copy.deepcopy(delta)
            if defect=="claimed zero":
                wrong["changes"][0]["after"]=(0,"3"*64)
            if defect=="unidentified bytes":
                wrong["full"]["bytes"]+=1
            if defect=="missing":
                wrong["changes"]=[]
            if defect=="unexplained file":
                wrong["full"]["count"]+=1
            with self.assertRaises(ValueError):
                v.reconcile(initial,wrong)
