# DoseWatch — Nexus Storage Report

**Server:** `nexus-dose.apps.ge-healthcare.net`
**Date:** 2026-08-19
**Method:** Nexus REST components API; disk size = sum of asset `fileSize`. Each Maven
artifact attributed to a source project by its `(groupId, artifactId)` taken from the
POMs under `C:\Users\250020392\project`.

---

## 1. Headline

The DoseWatch team's **Maven build output** (the `built-artifacts-*` and `dictionaries-*`
repositories) totals **509 GB**. Of that, **415 GB (81%) comes from the source projects
you shared**; the remaining **94 GB** belongs to other DoseWatch modules built from repos
not in your folder list.

Two projects dominate — **`dosewatch-all` (209 GB)** and **`DoseWatch-Deliverables`
(177 GB)** — together **386 GB = 76%** of the build-artifact storage.

---

## 2. Storage per shared project (your folders)

| # | Project folder | groupId(s) published | Storage | Share |
|--:|---|---|--:|--:|
| 1 | **dosewatch-all** | `com.serphydose*`, `com.ge.health.services.dose*`, `com.ge.hc.dosewatch*` | **208.6 GB** | 50.3% |
| 2 | **DoseWatch-Deliverables** | `com.gehc.services.dose*`, `com.gehc.installercommons.dosewatch` | **177.4 GB** | 42.8% |
| 3 | **dicom-listener** | `com.ge.health.services.dose:dicom-listener` | **14.7 GB** | 3.5% |
| 4 | **wildfly-integration-server** | `com.serphydose:WildFlyIntegrationServer` | **12.5 GB** | 3.0% |
| 5 | **InstallerCommons** | `com.gehc.installercommons` | **0.70 GB** | 0.2% |
| 6 | **Dictionaries-Installer** | `com.gehc.services.dose.dwdicoinstaller` | **0.55 GB** | 0.1% |
| 7 | **dictionaries-exporter** | `com.gehc.services.dose:dictionaries-exporter` | **0.14 GB** | <0.1% |
| 8 | **Dictionaries** | `com.serphydose:DoseWatchDictionaries` | **0.13 GB** | <0.1% |
|   | **Subtotal — shared folders** | | **414.6 GB** | **100%** |

**Not counted as separate projects:**
- **devstation2** — not a project; it is a WildFly runtime/deployment directory containing
  `dosewatch-all`'s own modules (e.g. `dose-front`). Its artifacts are counted under `dosewatch-all`.
- **bkp** — local backup copy; excluded to avoid double-counting.

---

## 3. Other DoseWatch modules (repos not in your folders) — 94 GB

| Module family | groupId | Storage |
|---|---|--:|
| ETL agents & jobs | `com.gehc.dwetl*` | 39.3 GB |
| GIBS (monitoring, dwib, scs, proxy, piper, daq) | `com.gehc.gibs*` | 26.2 GB |
| SCS installer | `com.gehc.installerscs` | 8.9 GB |
| Test framework (teepee) | `com.gehc.testing` | 4.6 GB |
| Misc GE health services | `com.ge.health.services` | 3.5 GB |
| DB utilities | `com.gehc.dbutils` | 3.4 GB |
| DataHub API | `com.gehc.datahub` | 1.3 GB |
| dcm4che fork (DICOM toolkit) | `org.dcm4che` | 1.2 GB |
| Monitoring / iiconfig / other | various | ~5.6 GB |

---

## 4. Full DoseWatch footprint (context)

The 509 GB above is Maven build output only. DoseWatch also owns non-Maven hosted
storage on the same server (not tied to these POMs):

| Repository | Type | Storage |
|---|---|--:|
| built-artifacts-release + -snapshot + dictionaries | maven | 509 GB |
| PIA_packages | raw | 46 GB |
| database-dumps | raw | 37 GB |
| cicd-tools | raw | 14 GB |
| ehl-iso + ehl-iso-release (ISOs) | raw | 10 GB |
| python-private, docker, npm, others | mixed | ~5 GB |
| **Total DoseWatch-owned** | | **≈ 630 GB** |

(Public proxy caches such as `maven-central`, `npm-central-registry`, `pypi` are **not**
DoseWatch storage and are excluded.)

---

## 5. Cleanup opportunities

- **built-artifacts-snapshot (155 GB):** timestamped SNAPSHOT builds accumulate. A
  "keep last N snapshots" policy typically reclaims the majority.
- **DoseWatch-Deliverables installers (`com.gehc.services.dose`, 177 GB in ~230 files):**
  each install4j build is ~365 MB and many old versions are retained — highest GB-per-file target.
- **Many retained release versions** of `DoseWatch-ear` / `-core-ejb` / `-web` (~0.2–0.4 GB each
  across 2020.x, 3.0.x, 3.1.x) under `dosewatch-all`.
- **database-dumps (37 GB, 16 objects)** — check whether old dumps can be dropped.
