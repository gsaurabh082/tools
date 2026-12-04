# Step 5b plan: Java events for ingestion refusals, filtering and cleanup

> **Superseded implementation note (this session):** the Java parts of this plan were first written as edits inside the DoseWatch
> repositories and were then removed. The same events are now produced by the DWTrace Java agent in `agent/`, which instruments the
> classes at load time and changes no DoseWatch source. The event schema, flags and decisions below still apply; the "hook lines",
> "copy the sink into the listener" and module-dependency discussion no longer apply. See `agent/README.md`.


Status: PLAN ONLY. No Java edited. Builds on steps 1, 2 (tag trace, done) and 5a (stored-state decoding, done).
Goal: record the ingestion decisions that leave **no database row** or whose rows are **deleted**, so R10's "discard reason / responsible rule / retained pixel data" can be answered with observed evidence.

## 1. Gaps this closes (each verified in source)

| # | Decision | Where (file) | Today | Why it is a gap |
| --- | --- | --- | --- | --- |
| G1 | Object refused: storage high watermark | `dicom-listener` `producer/DicomStorageProducer.verifyStorageRemaining` -> `calculateStorageRemainingInMBytes/InPercentage` throw `DicomJMSStorageException` | WARN log "Out of resources..." | No row, no outbox event |
| G2 | Pixel data not kept (low space) | same class, `enoughSpaceForPixelData` -> `keepPixelDataDependingOnRemainingDiskSpace` | Nothing recorded | R10 asks "pixel data retained?" |
| G3 | Association fully filtered out | `SerphyLink-ejb` `DicomAssociationMessagesConsumer.verifyStudyCompletionForRaw`, `StudyState.FULLY_FILTERED_OUT` | INFO `SL_CONSUMERS_A008` | No row for the filtered study |
| G4 | Duplicate images deleted | same class, `cleanDuplicateDicomObjectsInDatabase` -> `rawImageDAO.removeImage` | INFO `A062` + audit trace per id | Rows physically deleted |
| G5 | Message created with missing images | `storeAssociation`: `setNumberOfExpectedImages`, `setMissingSopInstanceUids` | Stored as columns | Fine to read; event adds *when* and the association link |
| G6 | Association deferred / retried | same consumer: `IncompleteStudyException`, `EmptyStudyException`, `PendingDicomDataRequest`, redelivery counter | Exception, then JMS redelivery or dead letter | Explains "why late / why never" |
| G7 | Creation skipped, data request completed | `storeAssociation` `DataRequestAcknowledgementState.COMPLETED` | DEBUG log | Looks like a lost message |

Not closable here: calling-AET / SOP-class refusals inside the external `CStoreSCP` (artifact not in this workspace) stay **Unknown** (decision D8 from the step 5 plan still open).

## 2. Module facts that shape the design
- `dicom-listener` (Spring Boot) depends on `DoseWatchDicomStack`, **not** on `DoseWatchTranslator`, so it cannot reuse the existing `trace` package.
- `SerphyLink-ejb` gets `DoseWatchTranslator` **transitively** through `SerphyCommons` (checked with `mvn -o dependency:tree`), and already imports `dosewatchtranslator.*` (`TranslatorService`). Note: the direct `DoseWatchTranslator` dependency in its pom is commented out; do not rely on that line, rely on the transitive path and verify it in CI.
- Both consumers run on hot paths: the listener's C-STORE thread and a JMS MDB.

## 3. Event contract (one new type; JSON lines, separate file prefix)
File: `ingestion-trace-YYYYMMDD.jsonl`. Reuses the metadata-only rules of the tag trace.

```json
{"v":1,"type":"ingestion","event_id":"<uuid>","ts":"...Z","host":"<node>","component":"listener|serphylink",
 "decision":"rejected|filtered_out|duplicates_removed|deferred|created|skipped|pixel_data_dropped",
 "reason":"storage_watermark_mbytes|storage_watermark_percent|fully_filtered|too_many_objects|incomplete_study|empty_study|pending_data_request|data_request_completed|low_space_pixel_data|ok",
 "calling_aet":"<aet>","association_ref":"<hash>","study_ref":"<hash>",
 "counts":{"expected":12,"stored":10,"missing":2,"removed":3},"redelivery":2,"natural_key":"<hash of association+study+decision+reason+redelivery>"}
```
- `natural_key` is deterministic: JMS redelivery re-emits the same decision, and DWTrace de-duplicates on it (random `event_id` alone would double count).
- No SOP lists, no values. Counts only; hashed identifiers with the same salt property (`dwtrace.trace.salt`).
- `calling_aet` is an infrastructure name, not patient data; DWTrace hides it in customer view like other identifiers.

## 4. Steps (small, sequential, each verified with `mvn -o` where possible)
**5b-1 (DoseWatchTranslator, no behavior change).** Give `TagTraceSink` an optional `filePrefix` (default `tag-trace-`, backward compatible). Add `IngestionTraceRecorder` (static facade, flag `dwtrace.trace.ingestion.enabled`, default false, same catch-all and counters). Unit tests: disabled writes nothing, schema, natural key stable, failure isolation, hashing. Runs here.
**5b-2 (SerphyLink-ejb).** Add one-line recorder calls at G3, G4 (after `removeImage` loop, with the removed count), G5, G6 (in the `catch` that rethrows, or where the exceptions are thrown), G7. Calls go **after** the decision, never before the DAO call, wrapped by the recorder's catch-all. Compile with `mvn -o -pl SerphyLink/SerphyLink-ejb compile`; existing `DicomAssociationMessageConsumer*Test` classes need Docker/Testcontainers, so you run them in CI.
**5b-3 (dicom-listener).** Copy the small sink into the listener package (decision D9), add `ListenerIngestionRecorder`, hook G1 at the two throw sites and G2 where the pixel-data decision is made. Listener tests: unit-level only here (`DicomListenerTest` needs Docker/Artemis).
**5b-4 (DWTrace, Python, runs here).** Generalize the reader to `ingestion-trace-*.jsonl`; dedupe on `natural_key`; show the events beside the 5a state ("Confirmed discarded" gains the listener or consumer reason; "Processing record missing" and "Configured to be rejected" stay derived only when an event proves it); extend `/api/events/coverage`; tests.

## 5. Risks and rollback
- **Transactions:** G4 and G5 run inside a transaction that can roll back after the event is written. Mitigation: emit after the DAO calls and mark the event `pre_commit:true`; DWTrace labels these "recorded before commit" and prefers the stored row when both exist.
- **Redelivery double counting:** handled by `natural_key`.
- **Listener thread:** offer-only, bounded queue, never blocks; the flag check is the first statement.
- **Disk growth / permissions in the listener container:** needs a writable volume and retention; off by default.
- **PHI:** hashes only; no UIDs, no values; AET shown only in technical view.
- **Rollback:** remove the hook lines and the new classes, or leave the flag off. No schema, API or message-format change.

## 6. Decisions needed
- D9: Listener gets a **copy** of the sink (recommended, pilot, zero cross-module coupling) or a new shared module (cleaner, but touches BOMs, Jenkins and release versioning)?
- D10: Include deferral events (G6)? They are the most frequent events; recommend yes but only first occurrence per natural key plus a counter.
- D11: Reuse the single `dwtrace.trace.salt` for both the tag trace and ingestion events (recommended) so DWTrace correlates by one salt.
- D12: Which writable directory should the listener container use (volume mount)?
- D13: Is recording the pixel-data decision (G2) wanted, or only refusals?

## 7. Verification
Here: `mvn -o` for 5b-1 tests, compile of 5b-2 and 5b-3, pytest for 5b-4. Yours: the Docker-dependent consumer and listener tests, and a real association through a test listener with `-Ddwtrace.trace.ingestion.enabled=true` to confirm the files appear and DWTrace reads them.
