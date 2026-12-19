"""Check the runner default independently of cloud provisioning."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"))
import sol_client as client
import visual_judge as judge


class Client(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.image = self.root / "test.png"
        self.image.write_bytes(b"fixture")
        self.item = dict(id="R08", description="Visible movement",
                         levels={k: k for k in ("0","0.25","0.5","0.75","1")})
        self.config = dict(bucket="unit",run="1"*32,package="e"*64,deadline=time.time()+60)

    def call(self):
        def check(_):
            return judge.evaluate(self.item, [(0, self.image)], self.root)
        return judge.run_check(self.item, check, {}, {"R08"})

    def test_consensus(self):
        def votes(*levels):
            return [dict(model="GPT-6.1 Sol", request_id=str(i), reason=f"frame {i}",
                         sufficient=True, level=v) for i, v in enumerate(levels)]
        rows = votes(.75, .5, .75)
        self.assertEqual(judge.consensus(rows, expected=.75), rows[0])
        self.assertEqual(judge.consensus(votes(0, .25, 0))["level"], 0)
        with self.assertRaisesRegex(ValueError, "anchor"):
            judge.consensus(rows, expected=.5)
        for invalid in (votes(.25, .75, .75), votes(1, 1), votes(0, 0, 0, 0),
                        [rows[0], rows[0], rows[1]], votes(.75, True, .75)):
            with self.assertRaises(ValueError):
                judge.consensus(invalid)

    def test_missing_route(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(RuntimeError,"No approved"):
            self.call()

    def test_storage_exchange(self):
        body = client.encode(dict(run=self.config["run"],item="R08"))
        with patch.object(client,"metadata",return_value=b"fixture") as identity, \
                patch.object(client,"transfer",side_effect=[b"{}", b'{"id": 1}']) as transfer:
            self.assertEqual(client.post("unit",body,time.time()+10), {"id":1})
            self.assertIn("urn%3Avisual-judge%3Av1%3A" + hashlib.sha256(body).hexdigest(), identity.call_args.args[0])
            self.assertEqual(transfer.call_args_list[0].args[2], b"fixture\n"+body)
            self.assertEqual(transfer.call_args_list[1].args[1], "receipts/"+"1"*32+"/R08.json")
        with patch.dict(os.environ, SOL_BROKER_AUDIENCE_PREFIX="urn:custom-judge:v2:"), \
                patch.object(client,"metadata",return_value=b"fixture") as identity, \
                patch.object(client,"transfer",side_effect=[b"{}", b'{"id": 2}']):
            self.assertEqual(client.post("unit",body,time.time()+10), {"id":2})
            self.assertIn("urn%3Acustom-judge%3Av2%3A" + hashlib.sha256(body).hexdigest(), identity.call_args.args[0])
        with patch.object(client,"metadata",return_value=b"fixture"), \
                patch.object(client,"transfer",side_effect=[b"{}",None,b"{}"]), \
                self.assertRaisesRegex(RuntimeError,"no verified decision"):
            client.post("unit",body,time.time()+10)

    def test_receipt(self):
        policy = json.loads(client.POLICY.read_bytes())
        def reply(service, body, deadline):
            sent = json.loads(body)
            self.assertEqual(sent["run"],self.config["run"])
            self.assertEqual(sent["item"],"R08")
            self.assertFalse(any(b in body for b in (b"max_output_tokens",b"max_completion_tokens")))
            return dict(protocol=2, readings=[dict(digest=hashlib.sha256(body).hexdigest(), protocol=2, wire_sha256="a"*64,
                        policy=hashlib.sha256(client.encode(policy)).hexdigest(),
                        model="gpt-6.1-sol", request_id=f"fixture-{i}", effort=policy["effort"],
                        output_limit="provider-default",
                        original_decision=json.dumps(dict(sufficient=True,level=.5,reason="Frame 0"))) for i in range(3)])
        with patch.dict(os.environ,SOL_RUNNER_CONFIG=json.dumps(self.config)), \
                patch.object(client,"post",reply), patch.object(client,"_seen",set()):
            self.assertEqual(self.call()[0],.5)
            self.assertTrue(list(self.root.glob("visual/*/provider.json")))
            with self.assertRaisesRegex(ValueError,"receipt mismatch"):
                self.call()
        with patch.dict(os.environ,SOL_RUNNER_CONFIG=json.dumps(self.config)), \
                patch.object(client,"post",lambda *args:dict(reply(*args), readings=[])), \
                self.assertRaisesRegex(ValueError,"receipt mismatch"):
            self.call()
        def reply_snapshot(service, body, deadline):
            batch = reply(service, body, deadline)
            for row in batch["readings"]:
                row["model"] = "visual-judge-snapshot"
            return batch
        with patch.dict(os.environ, SOL_RUNNER_CONFIG=json.dumps(self.config),
                        SOL_ALLOWED_MODELS="visual-judge-snapshot"), \
                patch.object(client, "post", reply_snapshot), patch.object(client, "_seen", set()):
            self.assertEqual(self.call()[0], .5)
        with patch.dict(os.environ, SOL_RUNNER_CONFIG=json.dumps(self.config)), \
                patch.object(client, "post", reply_snapshot), patch.object(client, "_seen", set()), \
                self.assertRaisesRegex(ValueError, "receipt mismatch"):
            self.call()


if __name__ == "__main__":
    unittest.main()
