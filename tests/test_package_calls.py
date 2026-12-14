import json
import unittest

from reflow.conformance import check
from reflow.server import validate
from research import package_calls as study
from tests.test_gateway import stream_fixture


class InstalledCallBodies(unittest.TestCase):
    def test_probes_replay_the_original_and_only_change_specified_fields(self):
        for api in study.PATHS:
            actual=[]
            def capture(body):
                actual.append(body)
                return iter(stream_fixture(api,True))
            check(capture,api,study.MODEL,"tools")
            self.assertEqual(len(actual),1)
            salts=set()
            for phase in ("before","after"):
                for variant in study.VARIANTS:
                    body=study.body(api,variant,phase)
                    validate(json.dumps(body).encode(),study.MODEL,responses=api=="responses")
                    if variant!="original":
                        salts.add(body.pop("cache_salt"))
                    if variant in study.INSTRUCTIONS:
                        if api=="chat":
                            instruction=body["messages"].pop(0)["content"]
                        else:
                            instruction=body.pop("instructions" if api=="responses" else "system")
                        self.assertEqual(instruction,study.INSTRUCTIONS[variant])
                    self.assertEqual(body,actual[0])
            self.assertEqual(len(salts),6)
