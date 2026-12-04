"""Assemble repo-level usage report from the completed scan log."""
import json
import os
import re

OUT = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(OUT, "progress.log")

# DoseWatch-owned = hosted repos (team publishes to them).
# Proxy repos mirror the public internet; group repos have no own storage.
PROXY = {
    "maven-central", "dcm4che", "jboss", "maven.ej-technologies.com", "jzy3d.org",
    "atlassian", "jenkins-ci", "confluent_maven", "jfrog", "redhat-proxy",
    "jaspersoft", "quarkus", "eds2-repository", "spring-proxy", "imagej",
    "atlassian-legacy", "nroduit_dcm4che", "spring-snap", "jitpack.io",
    "npm-central-registry", "ge-artifactory-eds-us-east", "pypi", "primefaces",
}

pat = re.compile(r"DONE (\S+) \[(\w+)\]: (\d+) comps / (\d+) assets / ([\d.]+) GB")
rows = []
seen = set()
for line in open(LOG, encoding="utf-8"):
    m = pat.search(line)
    if not m:
        continue
    name, fmt, comps, assets, gb = m.groups()
    if name in seen:
        continue
    seen.add(name)
    rows.append({
        "name": name,
        "format": fmt,
        "components": int(comps),
        "assets": int(assets),
        "size_gb": float(gb),
        "owner": "proxy(public)" if name in PROXY else "DoseWatch(hosted)",
    })

rows.sort(key=lambda r: r["size_gb"], reverse=True)
with open(os.path.join(OUT, "repo_usage.json"), "w", encoding="utf-8") as fh:
    json.dump(rows, fh, indent=2)

dose = [r for r in rows if r["owner"].startswith("DoseWatch")]
proxy = [r for r in rows if r["owner"].startswith("proxy")]
dose_total = sum(r["size_gb"] for r in dose)
proxy_total = sum(r["size_gb"] for r in proxy)

print(f"{'REPOSITORY':<32}{'FMT':<8}{'SIZE(GB)':>10}{'COMPS':>9}{'ASSETS':>9}  OWNER")
print("-" * 90)
for r in rows:
    print(f"{r['name']:<32}{r['format']:<8}{r['size_gb']:>10.3f}{r['components']:>9}{r['assets']:>9}  {r['owner']}")
print("-" * 90)
print(f"DoseWatch-owned (hosted) total : {dose_total:8.2f} GB across {len(dose)} repos")
print(f"Public proxy caches (partial)  : {proxy_total:8.2f} GB across {len(proxy)} repos")
print(f"NOTE: maven-central + npm-central-registry proxies were not fully scanned (irrelevant to ownership).")
