"""Model access through the Claude Code command line in headless mode, so no API key is stored here."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time


def ask(system: str, prompt: str, model: str, retries: int = 3) -> str:
    cmd = ["claude", "-p", "--model", model, "--output-format", "json", "--system-prompt", system, "--tools", "", "--strict-mcp-config", "--no-session-persistence"]
    for k in range(retries):
        try:
            j = json.loads(subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=300, cwd="/tmp", env={**os.environ, "MAX_THINKING_TOKENS": "0"}).stdout)
            if not j.get("is_error"):
                return j["result"]
        except (subprocess.TimeoutExpired, json.JSONDecodeError, KeyError):
            pass
        time.sleep(4 * (k + 1))
    raise RuntimeError("model call failed")


def last_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in the reply")
    return json.loads(m[0])
