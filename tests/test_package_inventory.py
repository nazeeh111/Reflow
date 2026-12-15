"""An installer must carry exactly the intended application files and launchers."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools.qualification import facts


def load(name):
    spec=importlib.util.spec_from_file_location("reflow_package_"+name,
                                              Path(__file__).parents[1]/"packaging"/(name+".py"))
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


with patch.dict(sys.modules,{"windows":load("windows")}):
    verify=load("verify")
    package=load("package")


class InstallerInventory(unittest.TestCase):
    def test_complete_install_tree_and_changed_public_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            with patch.object(package,"DIST",base):
                package.linux(base/"stage",False,"test-client")
            tree=base/"stage/data"
            output=io.StringIO()
            with contextlib.redirect_stdout(output):
                actual=verify.inventory(tree,"linux",False)
            inventory=output.getvalue().strip()
            self.assertEqual(facts([inventory,"Package inventory linux -1 invalid"]),[inventory])
            self.assertTrue(inventory.startswith(f"Package inventory linux {len(actual)} "))
            app=tree/"usr/lib/reflow"
            self.assertEqual(actual["usr/lib/reflow/README.md"],verify.content(package.BASE/"README.md"))
            extra=tree/"usr/share/additional.txt"
            extra.write_text("fixture")
            with self.assertRaisesRegex(ValueError,"unexpected file"):
                verify.inventory(tree,"linux",False)
            extra.unlink()
            code=app/"reflow/cli.py"
            code.write_text("fixture")
            with self.assertRaisesRegex(ValueError,"packaged source differs"):
                verify.inventory(tree,"linux",False)
            code.unlink()
            with self.assertRaisesRegex(ValueError,"missing file"):
                verify.inventory(tree,"linux",False)

    def test_windows_wrappers_and_native_binary_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            tree=base/"stage"
            with patch.object(package,"DIST",base):
                package.windows(tree,False,"test-client")
            with contextlib.redirect_stdout(io.StringIO()):
                verify.inventory(tree,"windows",False)
            extra=tree/"app/subfolder"/verify.MARKER
            extra.parent.mkdir()
            extra.write_text("{}")
            with self.assertRaisesRegex(ValueError,"unexpected file"):
                verify.inventory(tree,"windows",False)
            extra.unlink()
            folder=tree/"app/reflow/bin"
            folder.mkdir()
            (folder/"magnitude.json").write_text(json.dumps({"binary":"different.exe"}))
            with self.assertRaisesRegex(ValueError,"unexpected worker name"):
                verify.inventory(tree,"windows",True)

    def test_no_ambiguous_zip_names(self):
        data=io.BytesIO()
        with zipfile.ZipFile(data,"w") as z:
            z.writestr("App/test.txt","a")
            z.writestr("app/TEST.TXT","b")
        with zipfile.ZipFile(data) as z, self.assertRaisesRegex(ValueError,"duplicate"):
            verify.archive_members(z)
