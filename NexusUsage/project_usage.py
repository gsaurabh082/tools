"""
Attribute Nexus disk usage to local DoseWatch source projects.

For each maven component in the DoseWatch build/dictionary repos, read its
(group, artifactId) and match it to the source project that publishes it
(inventory built from every pom.xml under C:/Users/250020392/project).

Matching:
  1. exact (groupId, artifactId)  -> project
  2. else longest groupId-prefix  -> project (ambiguous prefixes flagged)
  3. else -> bucketed under "(unattributed)" by groupId

Saves incrementally to project_usage.json.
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
REPOS = [
    "built-artifacts-release", "built-artifacts-snapshot",
    "dictionaries-release", "dictionaries-snapshot",
]

GA = json.load(open(os.path.join(OUT, "project_ga.json"), encoding="utf-8"))
# exclude bkp (local backup copy, not a real published project)
GA.pop("bkp", None)

exact = {}          # (group, name) -> project
gid_owners = {}     # groupId -> set(projects)
for proj, pairs in GA.items():
    for g, a in pairs:
        exact.setdefault((g, a), proj)
        gid_owners.setdefault(g, set()).add(proj)


def attribute(group, name):
    if group is None:
        return "(unattributed)"
    if (group, name) in exact:
        return exact[(group, name)]
    # longest groupId prefix match
    best = None
    for gid, owners in gid_owners.items():
        if (group == gid or group.startswith(gid + ".")) and len(gid) > (len(best[0]) if best else -1):
            best = (gid, owners)
    if best:
        owners = best[1]
        return next(iter(owners)) if len(owners) == 1 else "AMBIGUOUS:" + "|".join(sorted(owners))
    return "(unattributed)"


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
    with open(os.path.join(OUT, "project_usage.json"), "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)


def main():
    proj_tot = {}          # project -> [bytes, components]
    unattributed = {}      # groupId -> [bytes, components]
    per_repo = {}          # repo -> bytes
    grand = 0
    for repo in REPOS:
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
                size = sum((asset.get("fileSize") or 0) for asset in comp.get("assets", []))
                rtot += size
                grand += size
                proj = attribute(group, name)
                b = proj_tot.setdefault(proj, [0, 0])
                b[0] += size
                b[1] += 1
                if proj == "(unattributed)":
                    u = unattributed.setdefault(group or "(none)", [0, 0])
                    u[0] += size
                    u[1] += 1
            pages += 1
            token = data.get("continuationToken")
            if pages % 25 == 0:
                per_repo[repo] = round(rtot / 1e9, 3)
                state = _snapshot(proj_tot, unattributed, per_repo, grand, done=False)
                save(state)
                print(f"[{time.strftime('%H:%M:%S')}] {repo}: {pages}p {rtot/1e9:.1f}GB (grand {grand/1e9:.1f})", flush=True)
            if not token:
                break
        per_repo[repo] = round(rtot / 1e9, 3)
        save(_snapshot(proj_tot, unattributed, per_repo, grand, done=False))
        print(f"[{time.strftime('%H:%M:%S')}] DONE {repo}: {rtot/1e9:.2f} GB", flush=True)
    save(_snapshot(proj_tot, unattributed, per_repo, grand, done=True))
    print("=== PROJECT USAGE COMPLETE ===", flush=True)
    for p in sorted(proj_tot, key=lambda k: -proj_tot[k][0]):
        print(f"  {proj_tot[p][0]/1e9:8.3f} GB  {proj_tot[p][1]:>6} comps  {p}", flush=True)


def _snapshot(proj_tot, unattributed, per_repo, grand, done):
    return {
        "done": done,
        "grand_total_gb": round(grand / 1e9, 3),
        "per_repo_gb": dict(per_repo),
        "projects": sorted(
            [{"project": p, "size_gb": round(v[0] / 1e9, 3), "components": v[1]}
             for p, v in proj_tot.items()],
            key=lambda x: x["size_gb"], reverse=True),
        "unattributed_by_groupId": sorted(
            [{"groupId": g, "size_gb": round(v[0] / 1e9, 3), "components": v[1]}
             for g, v in unattributed.items()],
            key=lambda x: x["size_gb"], reverse=True),
    }


if __name__ == "__main__":
    main()
