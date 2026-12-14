"""Installed mixed replay and its two front ends must preserve real failures."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from reflow import cli, conformance, protocols
from reflow.desktop import Desktop, RED
from research import conformance as source
from research import protocols as decoder


def report(count=0,stable=True):
    results=[]
    for i,api in enumerate(protocols.PATHS):
        for mode in ("text","schema","tools","cancel"):
            failed=i<count and mode=="tools"
            results.append(dict(wire=api,check=mode,passed=not failed,
                                reason="second lookup missing" if failed else None))
    return dict(stable=stable,passed=not count and stable,results=results)


class InstalledCheck(unittest.TestCase):
    def test_single_implementation(self):
        self.assertIs(source.replay,conformance.replay)
        self.assertIs(source.check,conformance.check)
        self.assertIs(protocols.decode,decoder.decode)
        self.assertIs(protocols.payload,decoder.payload)

    def test_cli_preserves_failed_rows_and_nonzero_status(self):
        with tempfile.TemporaryDirectory() as folder:
            home=Path(folder)
            for result in (report(),report(1),report(3),report(0,False)):
                with patch.object(conformance,"local_check",return_value=result) as probe, \
                     patch("sys.stdout",io.StringIO()) as stream:
                    status=cli.dispatch(cli.parser().parse_args(
                        ["--home",folder,"check","test-model","--port","8537"]))
                    self.assertEqual(status,0 if result["passed"] else 1)
                    probe.assert_called_once_with(home,"test-model",8537)
                    self.assertEqual(json.loads(stream.getvalue()),result)

    def test_wrong_file_or_busy_service_prevents_all_dispatch(self):
        key="a"*64
        state=dict(model="test",session="live",worker_sha256="b"*64,sha256="c"*64,
                   counters=dict(active=0,queued=0))
        with tempfile.TemporaryDirectory() as home, patch.object(conformance,"token",return_value=key), \
             patch.object(conformance,"status_at",return_value=state), \
             patch.object(conformance,"post",side_effect=AssertionError) as post:
            with patch.object(conformance.Library,"load",return_value=dict(sha256="e"*64)):
                with self.assertRaisesRegex(ValueError,"server weights"):
                    conformance.local_check(Path(home),"test")
            with patch.object(conformance.Library,"load",return_value=dict(sha256=state["sha256"])):
                for field in ("active","queued"):
                    state["counters"]=dict(active=0,queued=0)
                    state["counters"][field]=1
                    with self.assertRaisesRegex(ValueError,"busy"):
                        conformance.local_check(Path(home),"test")
            post.assert_not_called()

    def test_worker_exit_does_not_erase_the_offers(self):
        before=dict(model="test",session="worker",worker_sha256="a"*64,sha256="b"*64,device="cpu",
                    workload=dict(concurrency=1),counters=dict(active=0,queued=0,cancelled=0))
        with patch.object(conformance,"status_at",side_effect=[before]+[OSError("stopped")]*4), \
             patch.object(conformance,"post",side_effect=OSError("stopped")):
            results=conformance.replay(9527,"c"*64,"test",True)
        self.assertFalse(results["stable"] or results["passed"])
        self.assertEqual(len(results["results"]),12)
        self.assertEqual([r["failure"] for r in results["results"]],["OSError"]*12)

    def test_empty_first_delta_is_not_a_visible_cancellation_boundary(self):
        for api,event in (("responses",dict(type="response.output_text.delta",delta="")),
                          ("messages",dict(type="content_block_delta",delta=dict(type="text_delta",text=""))),
                          ("chat",dict(choices=[dict(delta=dict(content=""))]))):
            def empty():
                yield event
            with patch.object(conformance,"decode",return_value={"text":"6","calls":[]}):
                with self.assertRaisesRegex(ValueError,"no text event"):
                    conformance.check(lambda _:empty(),api,"test","cancel")

    def test_desktop_does_not_hide_a_partial_failure(self):
        ui=Mock()
        ui.home=Path("private")
        ui.current.return_value=("model",None)
        ui.job.side_effect=lambda task,finish,label:finish(task())
        with patch.object(conformance,"local_check",return_value=report(3)) as run:
            Desktop.check_apis(ui)
            run.assert_called_once_with(ui.home,"model")
            msg=ui.note.configure.call_args.kwargs
            self.assertIn("9/12",msg["text"])
            self.assertIn("second lookup",msg["text"])
            self.assertEqual(msg["fg"],RED)
        self.assertIn("12/12",conformance.describe_results(report()))
        self.assertIn("invalid",conformance.describe_results(report(0,False)))

    def test_do_not_close_an_already_finished_stream_as_cancelled(self):
        from research import direct_integrity
        delta=dict(choices=[dict(delta=dict(content="one"),finish_reason=None)])
        final=dict(choices=[dict(delta=dict(content="two"),finish_reason="stop")])
        for events in ([delta,final,"[DONE]"],[delta,"[DONE]",delta],[delta,{"error":"stopped"},delta]):
            with patch.object(direct_integrity,"post",return_value=(e for e in events)):
                with self.assertRaises(ValueError):
                    direct_integrity.interrupt(1,"fixture",{},"decode")
        with patch.object(direct_integrity,"post",return_value=(e for e in (delta,delta,final))):
            self.assertEqual(direct_integrity.interrupt(1,"fixture",{},"decode"),{"visible_chunks":2})
        with patch.object(conformance,"decode",return_value={"text":"6","calls":[]}):
            with self.assertRaisesRegex(ValueError,"ended before cancellation"):
                conformance.check(lambda _:(e for e in [final]),"chat","fixture","cancel")
