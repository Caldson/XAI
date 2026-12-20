from __future__ import annotations
import urllib.request

BASE = "http://127.0.0.1:4350"

def fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read().decode("utf-8", "replace")

if __name__ == "__main__":
    import json
    data = json.loads(fetch(BASE + "/v1/models"))
    print("XAI local models:", ", ".join(item["id"] for item in data["data"]))
