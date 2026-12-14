"""Server-side ComfyUI nodes. All pricing operations are public GETs."""
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://video-token.cc"
MODELS = ["happywan", "seedance-2-5", "seedance-2-5-flash", "wan3.0-video"]
SIZES = ["720p", "480p", "1080p"]
RATIOS = ["16:9", "9:16", "1:1"]
DURATION = ("INT", {"default": 5, "min": 4, "max": 30})
ID = re.compile(r"[a-zA-Z0-9_-]{1,160}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(path, key=None, payload=None, attempt=None):
    headers = {"Accept": "application/json", "User-Agent": "ComfyUI-VideoToken/1.0"}
    if key:
        headers["Authorization"] = "Bearer " + key
    if payload is not None:
        headers.update({"Content-Type": "application/json", "Idempotency-Key": attempt})
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(BASE + path, data=data, headers=headers)
    try:
        with build_opener(NoRedirect).open(req, timeout=30) as r:
            result = json.loads(r.read(2_000_000))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except HTTPError as e:
        raise RuntimeError(f"VideoToken HTTP {e.code}. Check the dashboard before retrying.") from None
    except (OSError, ValueError):
        raise RuntimeError("VideoToken request failed. Check the dashboard before retrying.") from None


def rates(resolution, seconds):
    if resolution not in SIZES or type(seconds) is not int or not 4 <= seconds <= 30:
        raise ValueError("Choose a supported resolution and 4 to 30 whole seconds.")
    result = {}
    for model in request("/api/pricing")["data"]:
        name = model.get("model_name")
        if name not in MODELS:
            continue
        for p in model.get("prices", []):
            if (p.get("currency") == "USD" and p.get("meter") == "seconds"
                    and p.get("input_mode") in ("all", "no_video")
                    and p.get("spec_key") == resolution):
                unit = Decimal(str(p.get("unit_size", 1)))
                price = Decimal(str(p["rate"]))
                if not all(x.is_finite() and x > 0 for x in (unit, price)):
                    raise ValueError("Invalid USD rate.")
                result[name] = seconds * price / unit
                break
    if not result:
        raise ValueError("No matching public rates.")
    return result


def money(value):
    return "$" + str(value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


class LiveOutput:
    CATEGORY = "VideoToken"
    FUNCTION = "run"
    OUTPUT_NODE = True

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")  # Prices and remote job status can change.


class BatchBudget(LiveOutput):
    RETURN_TYPES = ("STRING", "STRING", "FLOAT", "INT")
    RETURN_NAMES = ("report", "lowest_cost_model", "batch_usd", "affordable_shots")
    DESCRIPTION = "Live 720p, 480p or 1080p video estimates without an API key."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "resolution": (SIZES,), "seconds": DURATION,
            "shots": ("INT", {"default": 100, "min": 1, "max": 10000}),
            "takes_per_shot": ("INT", {"default": 1, "min": 1, "max": 10}),
            "budget_usd": ("FLOAT", {"default": 30, "min": 0.01, "max": 100000, "step": 0.01})
        }}

    def run(self, resolution, seconds, shots, takes_per_shot, budget_usd):
        budget = Decimal(str(budget_usd))
        if not budget.is_finite() or budget <= 0 or shots < 1 or takes_per_shot < 1:
            raise ValueError("Budget, shots and takes must be positive.")
        costs = rates(resolution, seconds)
        rows = []
        for model, take in sorted(costs.items(), key=lambda entry: entry[1]):
            shot = take * takes_per_shot
            rows.append((model, shot * shots, int(budget // shot)))
        msg = [f"{resolution} | {seconds}s | {shots} shots x {takes_per_shot} | {money(budget)} budget"]
        msg += [f"{name}  {money(cost)}  |  up to {count} shots" for name, cost, count in rows]
        msg += [name + "  unavailable" for name in MODELS if name not in costs]
        report = "\n".join(msg)
        name, cost, count = rows[0]
        return {"ui": {"text": [report]}, "result": (report, name, float(cost), count)}


def task_api(model):
    return "/v1/videos/" if model in ("happywan", "wan3.0-video") else "/v1/tasks/"


def build_job(model, prompt, resolution, seconds, ratio):
    job = dict(model=model, duration=seconds, resolution=resolution, ratio=ratio, generate_audio=True)
    if model in ("happywan", "wan3.0-video"):
        return "/v1/videos", dict(job, prompt=prompt)
    return "/v1/videos/generations", dict(job, content=[{"type": "text", "text": prompt}])


def submit_once(key, job_name, path, payload, directory):
    """Commit a reservation before the POST, including across workers and restarts."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    token = hashlib.sha256((key + "\0" + job_name).encode()).hexdigest()
    with closing(sqlite3.connect(directory / "jobs.sqlite3", timeout=10)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS jobs (token TEXT PRIMARY KEY, digest TEXT, task TEXT)")
        with db:
            new = db.execute("INSERT OR IGNORE INTO jobs VALUES(?,?,NULL)", (token, digest)).rowcount
        if not new:
            old, task = db.execute("SELECT digest, task FROM jobs WHERE token=?", (token,)).fetchone()
            if old != digest:
                raise ValueError("Job name already used with different inputs. Verify previous charges first.")
            if not task:
                raise RuntimeError("Submission uncertain. Check task history and use resume with its ID.")
            return task
        response = request(path, key, payload, "vt-" + token)
        task = response.get("task_id") or response.get("id")
        if not isinstance(task, str) or not ID.fullmatch(task):
            raise RuntimeError("Missing task ID. Check task history before any new submission.")
        with db:
            db.execute("UPDATE jobs SET task=? WHERE token=?", (task, token))
        return task


def poll(model, key, task, checks):
    if not ID.fullmatch(task):
        raise ValueError("Use the original task ID.")
    for i in range(checks):
        if i:
            time.sleep(5)
        try:
            result = request(task_api(model) + task, key)
        except RuntimeError as exc:
            raise RuntimeError(f"{exc} Resume task {task}.") from None
        status = str(result.get("status", "")).lower()
        if status in {"completed", "succeeded"}:
            for field in (result, result.get("output"), result.get("content")):
                if not isinstance(field, dict):
                    continue
                url = field.get("video_url") or field.get("url")
                if isinstance(url, str) and url.startswith("https://") and urlsplit(url).hostname:
                    return url
            raise RuntimeError(f"Missing HTTPS result for {task}. Check the dashboard.")
        if status not in {"running", "pending", "in_progress", "queued", "processing"}:
            raise RuntimeError(f"Task {task} stopped or returned an unknown state. Check the dashboard.")
    raise RuntimeError(f"Polling stopped. Task {task} may still finish. Use resume.")


class CloudClip(LiveOutput):
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("summary", "video_url", "task_id")
    DESCRIPTION = "Estimate is free. Generate spends provider credits. Resume only polls an existing task."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "mode": (["estimate", "generate", "resume"],),
            "model": (MODELS,),
            "prompt": ("STRING", {"multiline": True, "default": "An amber glass orange opens in soft light."}),
            "resolution": (SIZES,), "seconds": DURATION, "ratio": (RATIOS,),
            "max_usd": ("FLOAT", {"default": 0.30, "min": 0, "max": 1000, "step": 0.01}),
            "job_name_or_task_id": ("STRING", {"default": ""}),
            "allow_paid": ("BOOLEAN", {"default": False}),
            "checks": ("INT", {"min": 1, "max": 180, "default": 90})
        }}

    def run(self, mode, model, prompt, resolution, seconds, ratio, max_usd,
            job_name_or_task_id, allow_paid, checks):
        if model not in MODELS or mode not in ("estimate", "generate", "resume"):
            raise ValueError("Unknown mode or model.")
        job = job_name_or_task_id.strip()
        key = os.environ.get("VIDEOTOKEN_API_KEY", "").strip()
        if mode != "resume":
            price = rates(resolution, seconds).get(model)
            if price is None:
                raise ValueError("No per-second rate at this resolution. Try 720p.")
            label = f"{model} | {seconds}s {resolution} | estimated USD {price:f}"
            if mode == "estimate":
                return {"ui": {"text": [label]}, "result": (label, "", "")}
            limit = Decimal(str(max_usd))
            if allow_paid is not True or not limit.is_finite() or price > limit:
                raise ValueError(f"{label}. Paid mode disabled or quote exceeds max_usd.")
            if ratio not in RATIOS or not 1 <= len(prompt.strip()) <= 1500 or not ID.fullmatch(job):
                raise ValueError("Check prompt, ratio and unique job name (letters, digits, underscore, dash).")
        if not key:
            raise RuntimeError("Set VIDEOTOKEN_API_KEY on the ComfyUI server and restart.")
        if mode == "resume":
            task = job
        else:
            path, payload = build_job(model, prompt.strip(), resolution, seconds, ratio)
            task = submit_once(key, job, path, payload, Path.home() / ".comfyui-videotoken")
        url = poll(model, key, task, checks)
        note = f"{model} | {task} | complete"
        return {"ui": {"text": [note]}, "result": (note, url, task)}
