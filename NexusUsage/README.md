# Nexus Disk-Usage Scanner (nexus-dose)

Measures disk usage per repository on `https://nexus-dose.apps.ge-healthcare.net`
by iterating the Nexus REST **components API** and summing asset `fileSize`
(the admin/blobstore size endpoints require admin rights, which we don't have).

## Credentials

Read-only account is enough (used by default). Override via env vars:

```bash
export NEXUS_USER=user_read
export NEXUS_PW=p0bFdO00Yg63ZtI
```

## Scripts

| Script | What it does | Output |
|---|---|---|
| `nexus_usage.py` | Scans **all** hosted + proxy repos (skips group repos). Concurrent across repos, paginated per repo. Also buckets usage by top path segments. | `repo_usage.json`, `path_usage.json`, `progress.log` |
| `path_breakdown.py` | Focused module-level breakdown of `built-artifacts-release` and `built-artifacts-snapshot` (groupId-style path prefixes). Saves incrementally. | `path_breakdown.json` |
| `build_report.py` | Rebuilds the repo-level report from `progress.log` and tags each repo **DoseWatch(hosted)** vs **proxy(public)**. | `repo_usage.json` (printed table) |

## Run

```bash
python nexus_usage.py        # full scan (slow on large proxies: 10 items/page)
python path_breakdown.py     # just the two dominant DoseWatch repos
python build_report.py       # summarize from an existing progress.log
```

## Notes

- **Ownership model:** this is DoseWatch's dedicated Nexus, so *hosted* repos = what
  the DoseWatch team publishes and owns; *proxy* repos just cache the public internet
  (maven-central, npm registry, pypi, etc.) and are not DoseWatch storage.
- **Group** repos (serphydose, built-artifacts, dictionaries, proxy_repositories,
  dose-npm, python-group) have no storage of their own — they aggregate members.
- The components API returns only **10 items per request**, so large repos take a
  while. `nexus_usage.py` parallelizes across repos; per-repo paging is sequential
  (continuationToken).
- Last full scan (2026-08-19): **DoseWatch-owned ≈ 630 GB**, dominated by
  `built-artifacts-release` (353 GB) + `built-artifacts-snapshot` (155 GB) = 81%.
