"""Exhaust a small TLA+ model and require seven specific counterexamples."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from research.measure import file_hash

JAR = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
ROOT = Path(__file__).resolve().parents[1] / "research/ownership"
FAULTS = dict(live="LiveHasBacking", alias="SafeRelease", fence="SafeRelease",
              logical="ObservedReturn", peak="PeakFits", epoch="ValidReplay", numeric="ValidReplay")


def verify(jar):
    if file_hash(jar) != JAR:
        raise ValueError("requires the pinned TLA+ 1.7.4 checker")
    src = (ROOT/"Ownership.tla").read_bytes()
    config = (ROOT/"Ownership.cfg").read_text()
    if config.count('Fault = "sound"') != 1:
        raise ValueError("missing single control")
    report = dict(checker=JAR, model=hashlib.sha256(src).hexdigest(),
                  config=file_hash(ROOT/"Ownership.cfg"), witnesses={})
    for fault, expected in {"sound":None, **FAULTS}.items():
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/"Ownership.tla").write_bytes(src)
            (folder/"Ownership.cfg").write_text(config.replace('Fault = "sound"',f'Fault = "{fault}"'))
            result = subprocess.run(["java","-XX:+UseSerialGC","-Xmx128m","-cp",str(jar.resolve()),
                                     "tlc2.TLC","-workers","1","-config","Ownership.cfg","Ownership.tla"],
                                    capture_output=True,text=True,cwd=folder,timeout=120)
            text = result.stdout+result.stderr
        if expected is None:
            states = re.search(r"(\d+) distinct states found",text)
            if result.returncode or "No error has been found" not in text or not states:
                raise ValueError("control model failed\n"+text[-1200:])
            report["states"] = int(states[1])
        else:
            rule = re.search(r"Invariant (\w+) is violated",text)
            steps = re.findall(r"^State \d+: <(\w+)",text,re.M)
            if result.returncode != 12 or not rule or rule[1] != expected or len(steps)<2:
                raise ValueError("expected a counterexample for "+fault+"\n"+text[-1200:])
            report["witnesses"][fault] = dict(rule=rule[1], actions=steps[1:])
    return report


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar",type=Path)
    print(json.dumps(verify(parser.parse_args().jar),sort_keys=True))
