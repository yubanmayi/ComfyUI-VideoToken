"""Offline checks. Run python -m unittest discover from this directory."""
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import json
import vt_nodes as v

PRICES = {"data": [
    {"model_name": m, "prices": [{"spec_key": "720p", "unit_size": 1,
        "meter": "seconds", "currency": "USD", "input_mode": "no_video", "rate": p}]}
    for m, p in zip(v.MODELS, ["0.05", "0.11555", "0.0756", "0.045"])
]}


class Checks(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for p in [patch.object(v, "request"), patch.object(v.time, "sleep"),
                  patch.dict(v.os.environ, {"VIDEOTOKEN_API_KEY": "stub"}),
                  patch.object(Path, "home", return_value=Path(self.temp.name))]:
            mocked = p.start()
            self.addCleanup(p.stop)
            if getattr(p, "attribute", None) == "request":
                self.request = mocked
        self.args = dict(mode="generate", model="happywan", resolution="720p",
                         seconds=5, ratio="16:9", prompt="test", max_usd=.25,
                         job_name_or_task_id="glass1", allow_paid=True, checks=2)

    def clip(self, **updates):
        return v.CloudClip().run(**{**self.args, **updates})["result"]

    def test_free(self):
        self.request.return_value = PRICES
        with patch.dict(v.os.environ, {}, clear=True):
            r = v.BatchBudget().run("720p", 5, 100, 2, 30)["result"]
            self.assertEqual(r[1:], ("wan3.0-video", 45.0, 66))
            self.assertIn("up to 60 shots", r[0])
            self.assertEqual(self.clip(mode="estimate")[1:], ("", ""))
        self.assertTrue(all(c.args == ("/api/pricing",) for c in self.request.call_args_list))

    def test_block(self):
        self.request.return_value = PRICES
        for values in [dict(max_usd=.249), dict(allow_paid=False), dict(job_name_or_task_id=""),
                       dict(max_usd=float("nan")), dict(resolution="1080p")]:
            with self.assertRaises(ValueError):
                self.clip(**values)
        self.assertTrue(all(c.args == ("/api/pricing",) for c in self.request.call_args_list))

    def test_resubmit(self):
        ok = {"status":"completed", "video_url":"https://example.org/v.mp4"}
        self.request.side_effect = [PRICES, {"id":"task1"}, {"status":"queued"}, ok, PRICES, ok, PRICES]
        self.assertEqual(self.clip()[2], "task1")
        self.assertEqual(self.clip()[1], ok["video_url"])
        with self.assertRaises(ValueError):
            self.clip(prompt="new prompt")
        self.assertEqual(sum(len(c.args) == 4 for c in self.request.call_args_list), 1)

    def test_uncertain(self):
        self.request.side_effect = [PRICES, RuntimeError("offline"), PRICES]
        with self.assertRaises(RuntimeError):
            self.clip()
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            self.clip()
        self.assertEqual(self.request.call_count, 3)

    def test_resume(self):
        self.request.return_value = {"status":"succeeded","content":{"video_url":"https://example.org/o.mp4"}}
        self.assertEqual(self.clip(mode="resume", allow_paid=False, model="seedance-2-5")[2], "glass1")
        self.request.assert_called_once_with("/v1/tasks/glass1", "stub")

    def test_stop(self):
        for item in [{"status":"running"}, {"status":"failed"}, {}, {"status":"succeeded","url":"file:///tmp/x"}]:
            self.request.return_value = item
            with self.assertRaises(RuntimeError):
                self.clip(mode="resume")

    def test_routes(self):
        for model in v.MODELS:
            url, body = v.build_job(model, 'glass', '720p', 5, '16:9')
            self.assertEqual(body["model"], model)
            if model.startswith('seedance'):
                self.assertEqual(url, '/v1/videos/generations')
                self.assertEqual(body["content"][0]["text"], 'glass')
            else:
                self.assertEqual(url, '/v1/videos')
                self.assertEqual(body["prompt"], 'glass')

    def test_example(self):
        data = json.loads((Path(__file__).parent / "example_workflows/budget.json").read_text())
        for node in data["nodes"]:
            if node["type"] == "VTCloudClip":
                self.request.return_value = PRICES
                self.assertEqual(node["widgets_values"][0], "estimate")
                self.assertIs(node["widgets_values"][-2], False)
                self.assertFalse(v.CloudClip().run(*node["widgets_values"])["result"][2])
                self.request.assert_called_once_with("/api/pricing")
