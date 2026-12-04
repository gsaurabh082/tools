"""
Nexus disk-usage scanner for nexus-dose.

No admin/blobstore access, so real usage is measured by iterating the
components REST API per repository and summing asset fileSize.

Outputs:
  - repo_usage.json    : per-repository totals (size, components, assets)
  - path_usage.json    : per-repo breakdown by top path segments (ownership)
  - progress.log       : live progress
"""
import base64
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = "https://nexus-dose.apps.ge-healthcare.net/service/rest/v1"
USER = os.environ.get("NEXUS_USER", "user_read")
PW = os.environ.get("NEXUS_PW", "p0bFdO00Yg63ZtI")
OUT = os.path.dirname(os.path.abspath(__file__))
AUTH = "Basic " + base64.b64encode(f"{USER}:{PW}".encode()).decode()

# Depth of path segments to attribute ownership (e.g. com/gehc/dosewatch)
PATH_DEPTH = 3
WORKERS = 12

_print_lock = threading.Lock()
_prog_path = os.path.join(OUT, "progress.log")


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    with _print_lock:
        print(line, flush=True)
        with open(_prog_path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def api_get(url, tries=5):
    req = urllib.request.Request(url, headers={"Authorization": AUTH})
    last = None
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (403, 404):
                raise
            time.sleep(2 * (attempt + 1))
        except Exception as e:  # noqa
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def list_repos():
    return api_get(f"{BASE}/repositories")


def scan_repo(repo):
    name = repo["name"]
    fmt = repo["format"]
    total_size = 0
    n_components = 0
    n_assets = 0
    path_sizes = {}  # top path -> [size, assets]
    token = None
    pages = 0
    while True:
        url = f"{BASE}/components?repository={name}"
        if token:
            url += f"&continuationToken={token}"
        try:
            data = api_get(url)
        except urllib.error.HTTPError as e:
            log(f"  ! {name}: HTTP {e.code} (skipping)")
            break
        for comp in data.get("items", []):
            n_components += 1
            for asset in comp.get("assets", []):
                size = asset.get("fileSize") or 0
                total_size += size
                n_assets += 1
                path = asset.get("path", "") or ""
                segs = [s for s in path.split("/") if s]
                key = "/".join(segs[:PATH_DEPTH]) if segs else "(root)"
                bucket = path_sizes.setdefault(key, [0, 0])
                bucket[0] += size
                bucket[1] += 1
        pages += 1
        token = data.get("continuationToken")
        if pages % 50 == 0:
            log(f"  … {name}: {n_components} comps, {total_size/1e9:.2f} GB so far")
        if not token:
            break
    log(f"  DONE {name} [{fmt}]: {n_components} comps / {n_assets} assets / {total_size/1e9:.3f} GB")
    return {
        "name": name,
        "format": fmt,
        "type": repo["type"],
        "size_bytes": total_size,
        "components": n_components,
        "assets": n_assets,
        "paths": path_sizes,
    }


def main():
    open(_prog_path, "w").close()
    repos = list_repos()
    # group repos have no own storage; skip them for disk accounting
    scan_targets = [r for r in repos if r["type"] != "group"]
    log(f"{len(repos)} repos total; scanning {len(scan_targets)} (hosted+proxy), skipping groups")

    results = []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(scan_repo, r): r["name"] for r in scan_targets}
        for fut in as_completed(futs):
            try:
                results.append(fut.result())
            except Exception as e:  # noqa
                log(f"  ! {futs[fut]}: FAILED {e}")

    results.sort(key=lambda x: x["size_bytes"], reverse=True)

    repo_usage = [
        {k: r[k] for k in ("name", "format", "type", "size_bytes", "components", "assets")}
        for r in results
    ]
    with open(os.path.join(OUT, "repo_usage.json"), "w", encoding="utf-8") as fh:
        json.dump(repo_usage, fh, indent=2)

    path_usage = {
        r["name"]: sorted(
            [{"path": p, "size_bytes": v[0], "assets": v[1]} for p, v in r["paths"].items()],
            key=lambda x: x["size_bytes"], reverse=True,
        )
        for r in results
    }
    with open(os.path.join(OUT, "path_usage.json"), "w", encoding="utf-8") as fh:
        json.dump(path_usage, fh, indent=2)

    grand = sum(r["size_bytes"] for r in results)
    log(f"ALL DONE. Grand total (hosted+proxy): {grand/1e9:.2f} GB")
    log("Top 15 repos:")
    for r in results[:15]:
        log(f"  {r['size_bytes']/1e9:8.3f} GB  {r['name']}")


if __name__ == "__main__":
    main()
