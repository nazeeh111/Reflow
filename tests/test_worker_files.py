import asyncio
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from reflow import engine
from reflow.models import private_dir, token
from reflow.plan import Workload


class WorkerFiles(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=private_dir(Path(tmp.name))
        self.client=token(self.home)
        self.log=self.home/"startup-worker.log"
        self.info={"name":"example","engine":"llama"}
        self.files=[]
        self.secrets=[]

    async def startup(self,diagnostics=True):
        async def start(*cmd,stderr,**kwargs):
            key=Path(cmd[cmd.index("--api-key-file")+1])
            self.files.append(key)
            self.assertNotEqual(key,self.home/"server.key")
            raw=key.read_text("ascii").strip()
            self.assertNotIn(raw,str(cmd))
            self.assertNotEqual(raw,self.client)
            self.secrets.append(raw)
            if os.name=="posix":
                self.assertEqual(stat.S_IMODE(key.stat().st_mode),0o600)
            if diagnostics:
                self.assertTrue(os.path.samestat(os.fstat(stderr.fileno()),self.log.stat()))
                if os.name=="posix":
                    self.assertEqual(stat.S_IMODE(self.log.stat().st_mode),0o600)
                stderr.write(b"startup")
            else:
                self.assertEqual(stderr,asyncio.subprocess.DEVNULL)
            raise InterruptedError("stop before launch")

        with (patch.object(engine.socket,"socket") as sock,
              patch.object(engine,"executable",return_value=Path("mock-worker")),
              patch.dict(os.environ,{"REFLOW_DIAGNOSTICS":"1" if diagnostics else "0"}),
              patch.object(asyncio,"create_subprocess_exec",new=AsyncMock(side_effect=start))):
            sock.return_value.__enter__.return_value.getsockname.return_value=("127.0.0.1",9528)
            with self.assertRaisesRegex(InterruptedError,"stop before launch"):
                async with engine.worker(self.home,self.info,Workload(),"cpu"):
                    self.fail("unexpected launch")

    def test_private_worker_files_and_cleanup_on_failed_start(self):
        mask=os.umask(0o022)
        try:
            asyncio.run(self.startup(False))
            self.assertFalse(self.log.exists())
            self.log.write_bytes(b"older log")
            asyncio.run(self.startup())
            self.assertEqual(self.log.read_bytes(),b"startup")
        finally:
            os.umask(mask)
        self.assertEqual(len(set(self.secrets)),2)
        self.assertFalse(any(k.parent.exists() for k in self.files))
        self.assertEqual(self.client,token(self.home))

    def test_diagnostics_refuse_to_truncate_a_link(self):
        keep=self.home/"preserve.txt"
        keep.write_bytes(b"unchanged")
        self.log.hardlink_to(keep)
        with self.assertRaises(ValueError):
            asyncio.run(self.startup())
        self.assertEqual(keep.read_bytes(),b"unchanged")
        self.assertEqual(self.files,[])
