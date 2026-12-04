# Runtime tag-consumption trace (Option B: JSON-lines sink behind a feature flag)

> **Superseded implementation note (this session):** the Java parts of this plan were first written as edits inside the DoseWatch
> repositories and were then removed. The same events are now produced by the DWTrace Java agent in `agent/`, which instruments the
> classes at load time and changes no DoseWatch source. The event schema, flags and decisions below still apply; the "hook lines",
> "copy the sink into the listener" and module-dependency discussion no longer apply. See `agent/README.md`.


Status: Steps 1, 2 and 4 DONE (step 3, running the module tests where Docker works, is yours) (approved with D2 = first resolution only, D3 = reuse gson, hashed study_ref default). Step 2: `TranslatedDicomDataProducer` gained a `traceResolved` helper plus 8 one-line calls (first resolution and cache hit in each of `getElement`, the reference `getElement`, `getElementsIteration`, `getElements`); diff is +40/-0, no resolution logic changed. `TagTraceHooksTest` (5 tests, no Docker) passes with the recorder tests: 12/12. Early-return paths (element not found, no reference) are not traced; errors swallowed inside `getElement` appear as `empty`. Step 4: DWTrace `app/runtime_events.py` (tolerant JSONL reader, hash-compatible with the Java recorder, verified against `TagTraceRecorder` output for salt/UID), runtime labels in the study trace, `GET /api/events/coverage`, 6 tests. Step 5 (listener/outbox ingestion events) not started.
Step 1 delivered in DoseWatchTranslator: `trace/TagTraceSink.java`, `trace/TagTraceRecorder.java`, `trace/TagTraceRecorderTest.java` (7 tests, run with Maven: pass). No hooks yet, so runtime behavior is unchanged.
Note: Maven 3.9 + JDK 21 do run in this sandbox (`JAVA_HOME=<Corretto 21>; mvn -o -pl dosewatch/Libs/DoseWatchTranslator test -Dtest=...`). Tests that need Docker/Testcontainers (e.g. TranslatedDicomDataProducerTest, formula tests) fail here for that reason, before and after this change.
Open: D1 (default output directory) still defaults to `${java.io.tmpdir}/dwtrace`; D4 (salt policy) — with no salt the hash is unsalted, set `dwtrace.trace.salt` in real use.

## 1. Goal
Record, at the moment DoseWatch reads a translator element, which element/tag path was read for which message, so DWTrace can label
dependencies "Observed at runtime" instead of "Configured mapping". Metadata only: no DICOM values (PHI) are written.

## 2. Current behavior (read from source)
- `TranslatedDicomDataProducer` (DoseWatchTranslator, `beans/`) is the single place a translator element becomes a DICOM value.
- Read entry points that resolve a tag/SR path or formula:
  - `getElement(String, List)` — line ~2682. Has an element cache (`cacheElementRef`); resolves `dictElem.getDicomTag()`, VR (or `OverrideVr`), SR vs standard path, or `formula`.
  - `getElement(String, String, String, List)` — private, reference-scoped read (~2815).
  - `getElementsIteration(String, String, List)` — public, `cacheElements` keyed `name|refValue` (~2967).
  - `getElements(String, List)` — public, `cacheElements` keyed by name (~3179).
  - `getElementSecure*`, `getBooleanElement`, `getIntegerElement`, `getDoubleElement` delegate to the above.
- Identity available in the class: `dataProducer` (`DicomDataProducer`: `getStudyInstanceUid()`, `getSopInstanceUid()`, `getSopClassUid()`, `getAetProducer()`), `translator` (code), `imageTranslator`. `DicomMessage` also has `getId()`.
- The class is `Serializable`; it has no sink of its own, and a grep of DoseWatchTranslator and DoseWatchIntegration found no system-property or environment feature-flag pattern, so a JVM property is the lightest new convention.
- Callers are the translator manager, sorter, calculator and algorithm code in DoseWatchIntegration/DoseWatchTranslator.

## 3. Proposed behavior
One event per (message, translator, element, scope) when an element is first resolved:

```json
{"v":1,"event_id":"<uuid>","ts":"2026-..Z","host":"<node>","study_uid":"...","sop_instance_uid":"...","message_id":1304,
 "translator":"RAW_CT_GENERIC_2","image_translator":null,"element":"Series Number","tag_path":"0020/0011",
 "vr":"IS","source":"tag|sr|formula","scope":"element|elements|iteration","ref_element":null,
 "outcome":"found|empty|error|cache_hit","count":1}
```
- `outcome` and `count` only; never the value. Formula elements record the formula name and `source=formula`; their inputs record their own events because `applyFormula` re-enters `getElement`.
- Cache hits are recorded once with `outcome=cache_hit` (or skipped; see decision D2) so counts are not inflated.
- `study_uid` is an identifier: write it only when `dwtrace.trace.identifiers=true` (default false → a salted hash `study_ref`).

## 4. Design
New package `com.serphydose.dosewatchtranslator.trace` (DoseWatchTranslator module, no new dependencies):
- `TagTraceRecorder` — static facade, all-static so the `Serializable` producer holds no new field.
  - `static final boolean ENABLED = Boolean.getBoolean("dwtrace.trace.enabled")`, read once. First line of every hook: `if (!ENABLED) return;` → off means one branch, no allocation.
  - `record(...)` wraps everything in `try { ... } catch (Throwable t)` with a rate-limited WARN; never rethrows (CLAUDE.md "new logic in an existing pipeline").
- `TagTraceSink` — bounded `ArrayBlockingQueue` (default 10,000) + one daemon writer thread appending JSON lines with `java.nio` to `${dwtrace.trace.dir}/tag-trace-YYYYMMDD.jsonl`; size/day rollover; `offer()` drops when full and counts drops (drop counter written as a periodic `{"type":"health"}` line). Writer failure disables the sink, not DoseWatch.
- JSON built by hand with escaping (no new JSON dependency; `gson` is already on the classpath, may reuse — see D3).
- Hooks (4 call sites, each one line after the value is resolved): `getElement(..., images)`, the private reference `getElement`, `getElementsIteration`, `getElements`.

Properties (all default off/safe): `dwtrace.trace.enabled=false`, `dwtrace.trace.dir`, `dwtrace.trace.queue=10000`, `dwtrace.trace.identifiers=false`, `dwtrace.trace.maxBytes`.

## 5. DWTrace side (Python, testable here)
- `app/runtime_events.py`: read JSONL (tolerate partial lines, duplicate `event_id`, out-of-order), index by study/translator/element/tag path.
- Study trace and Tag usage: mark rows "Observed at runtime" with event counts and first/last time; keep "Configured" when no event; "Unknown" (never zero) when tracing was off for that study. Report drop counts and coverage window.
- Setting `DWTRACE_EVENTS_DIR`; endpoint `GET /api/events/coverage`.

## 6. Tests (JUnit 5 + Mockito, repo pattern)
- Recorder disabled: no sink call, no allocation of event objects (static flag reset by reflection in `@AfterEach`).
- Recorder enabled: found / empty / cache-hit / formula events; no value text in output.
- Hook safety: sink throws → `getElement` still returns the correct value.
- Sink: queue full → drops counted, caller not blocked; malformed path/escaping.
- Fixture via `DicomOutputStream(buffer, UID.ExplicitVRLittleEndian).writeDataset(null, attributes)` and `Dcm4che3ConvertUtils.loadDICOMAttributes(bytes).getData()` per CLAUDE.md §5.
- Python: dedupe, partial-line tolerance, coverage labelling, Unknown-not-zero.

## 7. Risks and rollback
- Hot path: the producer is called very often. Mitigation: static final flag first; measure with the existing translator tests before/after.
- Concurrency: translated producers may be used from several threads; recorder is stateless apart from the thread-safe queue.
- Disk growth: size/day rollover plus a retention setting; off by default.
- PHI: no values; identifiers hashed by default.
- Rollback: remove the 4 hook lines and the `trace` package, or leave the flag off (default). No schema, API or serialized-format change.

## 8. Steps (each small, sequential)
1. Add `trace` package + unit tests (recorder, sink) — no hooks yet.
2. Add the 4 hook lines + hook-safety test.
3. Run the module tests yourself (`mvn -pl dosewatch/Libs/DoseWatchTranslator test`).
4. DWTrace reader + labels + tests (verifiable here).
5. Later: listener/outbox ingestion events and discard reasons (separate change).

## 9. Decisions needed
- D1: Event destination directory convention on your environments (default `${wildfly.log.dir}/dwtrace`?).
- D2: Record cache hits as events, or only first resolution per message? (Recommended: first resolution only, plus a counter.)
- D3: Reuse `gson` (already a dependency) for serialization? (Recommended: yes.)
- D4: Is hashed `study_ref` acceptable as the default correlation key in DWTrace (needs the same salt)?
