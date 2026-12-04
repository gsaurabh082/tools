"""
Path-level breakdown of the two dominant DoseWatch repos
(built-artifacts-release, built-artifacts-snapshot).

Aggregates asset sizes by Maven groupId-style path prefixes so we can see
which DoseWatch modules consume the space. Saves incrementally.
"""
import base64
import json
import os
import time
import urllib.request

BASE = "https://nexus-dose.apps.ge-healthcare.net/service/rest/v1"
USER = os.environ.get("NEXUS_USER", "user_read")
PW = os.environ.get("NEXUS_PW", "p0bFdO00Yg63ZtI")
AUTH = "Basic " + base64.b64encode(f"{USER}:{PW}".encode()).decode()
OUT = os.path.dirname(os.path.abspath(__file__))
REPOS = ["built-artifacts-release", "built-artifacts-snapshot"]
DEPTH = 4  # com/gehc/<x>/<y>


def api_get(url, tries=6):
    req = urllib.request.Request(url, headers={"Authorization": AUTH})
    last = None
    for a in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa
            last = e
            time.sleep(2 * (a + 1))
    raise last


def save(state):
    with open(os.path.join(OUT, "path_breakdown.json"), "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)


def main():
    state = {}
    for repo in REPOS:
        buckets = {}
        token = None
        pages = 0
        total = 0
        while True:
            url = f"{BASE}/components?repository={repo}"
            if token:
                url += f"&continuationToken={token}"
            data = api_get(url)
            for comp in data.get("items", []):
                for asset in comp.get("assets", []):
                    size = asset.get("fileSize") or 0
                    total += size
                    segs = [s for s in (asset.get("path") or "").split("/") if s]
                    key = "/".join(segs[:DEPTH]) if segs else "(root)"
                    b = buckets.setdefault(key, [0, 0])
                    b[0] += size
                    b[1] += 1
            pages += 1
            token = data.get("continuationToken")
            if pages % 25 == 0:
                ranked = sorted(
                    [{"path": k, "size_gb": round(v[0] / 1e9, 3), "assets": v[1]}
                     for k, v in buckets.items()],
                    key=lambda x: x["size_gb"], reverse=True)
                state[repo] = {"scanned_gb": round(total / 1e9, 2), "done": False, "top": ranked}
                save(state)
                print(f"[{time.strftime('%H:%M:%S')}] {repo}: {pages} pages, {total/1e9:.1f} GB", flush=True)
            if not token:
                break
        ranked = sorted(
            [{"path": k, "size_gb": round(v[0] / 1e9, 3), "assets": v[1]}
             for k, v in buckets.items()],
            key=lambda x: x["size_gb"], reverse=True)
        state[repo] = {"scanned_gb": round(total / 1e9, 2), "done": True, "top": ranked}
        save(state)
        print(f"[{time.strftime('%H:%M:%S')}] DONE {repo}: {total/1e9:.2f} GB, {len(ranked)} groups", flush=True)
    print("PATH BREAKDOWN COMPLETE", flush=True)


if __name__ == "__main__":
    main()
