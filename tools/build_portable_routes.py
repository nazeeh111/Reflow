"""Build the Darwin test client against the same archives as llama-server."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess

from reflow.protocols import require
from . import build


def compile_client(root,output,*,live_slots=False,slot_math=False):
    """Use a trusted CPU/Metal static build produced by tools.build."""
    require(platform.system()=="Darwin" and platform.machine()=="arm64","Apple Silicon check only")
    source=root/"build/llama"
    target=root/"build/llama-build"
    worker=root/"reflow/bin"
    server=worker/"llama-server"
    metadata=json.loads((worker/"llama.json").read_bytes())
    require(build.git(source,"rev-parse","HEAD")==build.LOCK["llama"]["commit"]
            and not build.git(source,"status","--porcelain") and
            metadata==dict(commit=build.LOCK["llama"]["commit"],binary=server.name,name="llama",
                           sha256=build.hash_file(server),patch=build.hash_file(build.FALLBACK_PATCH)),
            "unverified worker or patch")
    build.check_inputs(source,"llama")
    libs=[target/v for v in (
        "tools/server/libllama-server-impl.a","tools/server/libserver-context.a",
        "common/libllama-common.a","common/libllama-common-base.a","tools/mtmd/libmtmd.a",
        "src/libllama.a","ggml/src/libggml.a","ggml/src/libggml-cpu.a","ggml/src/ggml-blas/libggml-blas.a",
        "ggml/src/ggml-metal/libggml-metal.a","ggml/src/libggml-base.a","vendor/hash/libvendor-hash.a",
        "ui/apps/chat/libllama-ui.a","vendor/cpp-httplib/libcpp-httplib.a")]
    include=(source/"tools/server",target/"tools/server",source/"common",source/"vendor",
             source/"include",source/"ggml/include",source/"tools/mtmd",target/"ui/apps/chat")
    archives={v.name:build.hash_file(v) for v in libs}
    (output/"reflow/bin").mkdir(parents=True,mode=0o700)
    shutil.copy2(server,output/"reflow/bin/llama-server")
    require(not (slot_math and live_slots),"choose one client")
    name="slot_math" if slot_math else "live_slots" if live_slots else "portable_routes"
    probe=output/name.replace("_","-")
    cpp=build.ROOT/"research"/(name+".cpp")
    if slot_math:
        from research.slot_math import source as slot_source
        cpp=output/"slot_math.cpp"
        cpp.write_bytes(slot_source())
    subprocess.run(["/usr/bin/clang++","-arch","arm64","-O3","-DNDEBUG","-std=gnu++17",
                    "-DGGML_USE_BLAS","-DGGML_USE_CPU","-DGGML_USE_METAL",
                    *["-I"+str(p) for p in include],cpp,"-o",probe,*libs[:9],"-framework","Accelerate",
                    *libs[9:11],"-lm","-framework","Foundation","-framework","Metal",
                    "-framework","MetalKit",*libs[11:]],check=True)
    require(archives=={v.name:build.hash_file(v) for v in libs} and
            metadata["sha256"]==build.hash_file(output/"reflow/bin/llama-server"),
            "inputs changed during link")
    return dict(archives=archives,inputs=metadata,cpp=build.hash_file(cpp),binary=build.hash_file(probe))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output",type=Path,help="new private folder for the probe and worker copy")
    ap.add_argument("--root",type=Path,default=build.ROOT,help="trusted build root")
    ap.add_argument("--live-slots",action="store_true",help="use the two-reader interruption client")
    ap.add_argument("--slot-math",action="store_true",help="check logits in a fresh two-slot server context")
    args=ap.parse_args()
    output=args.output.resolve()
    output.mkdir(mode=0o700,parents=True,exist_ok=False)
    result=compile_client(args.root.resolve(),output,live_slots=args.live_slots,slot_math=args.slot_math)
    (output/"link.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print(result["binary"])
