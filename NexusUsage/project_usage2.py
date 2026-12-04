"""
Deterministic per-project Nexus disk attribution (v2).

Fixes v1's AMBIGUOUS/unattributed buckets with explicit groupId+artifactId
routing rules. bkp/ and devstation2/ are excluded as source projects:
  - bkp        = local backup copy
  - devstation2 = a WildFly runtime/deployment dir (contains dosewatch-all's
                  own modules like dose-front); its artifacts route to owners.

Repos scanned concurrently to reduce wall time. Saves project_usage_final.json.
"""
import base64
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://nexus-dose.apps.ge-healthcare.net/service/rest/v1"
USER = os.environ.get("NEXUS_USER", "user_read")
PW = os.environ.get("NEXUS_PW", "p0bFdO00Yg63ZtI")
AUTH = "Basic " + base64.b64encode(f"{USER}:{PW}".encode()).decode()
OUT = os.path.dirname(os.path.abspath(__file__))
REPOS = [
    "built-artifacts-release", "built-artifacts-snapshot",
    "dictionaries-release", "dictionaries-snapshot",
]


def attribute(group, name):
    g = group or ""
    if g.startswith("com.gehc.services.dose.dwdicoinstaller"):
        return "Dictionaries-Installer"
    if g.startswith("com.gehc.installercommons.dosewatch"):
        return "DoseWatch-Deliverables"
    if g == "com.gehc.installercommons" or g.startswith("com.gehc.installercommons."):
        return "InstallerCommons"
    if g == "com.gehc.services.dose" or g.startswith("com.gehc.services.dose."):
        return "dictionaries-exporter" if name == "dictionaries-exporter" else "DoseWatch-Deliverables"
    if g == "com.serphydose" or g.startswith("com.serphydose."):
        if name == "WildFlyIntegrationServer":
            return "wildfly-integration-server"
        if name == "DoseWatchDictionaries":
            return "Dictionaries"
        return "dosewatch-all"
    if g.startswith("com.ge.hc.dosewatch"):
        return "dosewatch-all"
    if g == "com.ge.health.services.dose" or g.startswith("com.ge.health.services.dose."):
        return "dicom-listener" if name == "dicom-listener" else "dosewatch-all"
    return "OTHER:" + (group or "(none)")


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


def scan(repo):
    proj = {}
    other = {}
    token = None
    pages = 0
    rtot = 0
    while True:
        url = f"{BASE}/components?repository={repo}"
        if token:
            url += f"&continuationToken={token}"
        data = api_get(url)
        for comp in data.get("items", []):
            group = comp.get("group")
            name = comp.get("name")
            size = sum((a.get("fileSize") or 0) for a in comp.get("assets", []))
            rtot += size
            who = attribute(group, name)
            if who.startswith("OTHER:"):
                b = other.setdefault(who[6:], [0, 0])
            else:
                b = proj.setdefault(who, [0, 0])
            b[0] += size
            b[1] += 1
        pages += 1
        token = data.get("continuationToken")
        if pages % 25 == 0:
            print(f"[{time.strftime('%H:%M:%S')}] {repo}: {pages}p {rtot/1e9:.1f}GB", flush=True)
        if not token:
            break
    print(f"[{time.strftime('%H:%M:%S')}] DONE {repo}: {rtot/1e9:.2f} GB", flush=True)
    return repo, rtot, proj, other


def main():
    proj_tot, other_tot, per_repo = {}, {}, {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for repo, rtot, proj, other in ex.map(scan, REPOS):
            per_repo[repo] = round(rtot / 1e9, 3)
            for k, v in proj.items():
                b = proj_tot.setdefault(k, [0, 0]); b[0] += v[0]; b[1] += v[1]
            for k, v in other.items():
                b = other_tot.setdefault(k, [0, 0]); b[0] += v[0]; b[1] += v[1]

    shared_total = sum(v[0] for v in proj_tot.values())
    other_total = sum(v[0] for v in other_tot.values())
    result = {
        "grand_total_gb": round((shared_total + other_total) / 1e9, 3),
        "per_repo_gb": per_repo,
        "shared_folders_total_gb": round(shared_total / 1e9, 3),
        "other_dosewatch_total_gb": round(other_total / 1e9, 3),
        "projects": sorted(
            [{"project": p, "size_gb": round(v[0] / 1e9, 3), "components": v[1]}
             for p, v in proj_tot.items()], key=lambda x: -x["size_gb"]),
        "other_dosewatch_by_groupId": sorted(
            [{"groupId": g, "size_gb": round(v[0] / 1e9, 3), "components": v[1]}
             for g, v in other_tot.items()], key=lambda x: -x["size_gb"]),
    }
    json.dump(result, open(os.path.join(OUT, "project_usage_final.json"), "w"), indent=2)
    print("\n=== FINAL: storage per shared project ===", flush=True)
    for p in result["projects"]:
        print(f"  {p['size_gb']:8.3f} GB  {p['components']:>6} comps  {p['project']}", flush=True)
    print(f"  --------")
    print(f"  {result['shared_folders_total_gb']:8.3f} GB  = your shared folders", flush=True)
    print(f"  {result['other_dosewatch_total_gb']:8.3f} GB  = other DoseWatch modules (repos not shared)", flush=True)
    print(f"  {result['grand_total_gb']:8.3f} GB  = TOTAL (4 maven repos)", flush=True)
    print("PROJECT USAGE V2 COMPLETE", flush=True)


if __name__ == "__main__":
    main()
