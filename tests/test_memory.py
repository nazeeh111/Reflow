import json
import unittest
from research.memory import summarize, snapshot


class Census(unittest.TestCase):
    def test_physical_observation(self):
        store = {"DeviceMemory": {"uuid": "never-publish"}}
        data = {"census": {"serving": {"group_places": 1, "group_capacity": 4},
                           "stores": [{"store": store, "model_bytes": 100, "context_bytes": 20,
                                       "compute_bytes": 54, "auxiliary_bytes": 0}]},
                "stores": [{"store": store, "headroom_bytes": 300}]}
        value = summarize(data)
        self.assertNotIn("never-publish", json.dumps(value))
        self.assertEqual(value["stores"][0]["charged"], 174)
        self.assertEqual(value["stores"][0]["headroom"], 300)
        self.assertIsNone(value["stores"][0]["proven_reclaimable"])
        for bad in ([], data["stores"] * 2, [{"store": store, "headroom_bytes": -1}]):
            with self.assertRaises(ValueError):
                summarize(dict(data, stores=bad))
        self.assertEqual(snapshot(lambda *a: (401, {}), 1, None), {"http": 401})
        self.assertIn("error", snapshot(lambda *a: (200, {}), 1, None))
