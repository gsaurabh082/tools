# Step 5 plan: ingestion, discard and rejection evidence

> **Superseded implementation note (this session):** the Java parts of this plan were first written as edits inside the DoseWatch
> repositories and were then removed. The same events are now produced by the DWTrace Java agent in `agent/`, which instruments the
> classes at load time and changes no DoseWatch source. The event schema, flags and decisions below still apply; the "hook lines",
> "copy the sink into the listener" and module-dependency discussion no longer apply. See `agent/README.md`.


Status: 5a DONE (DWTrace only: `app/ingestion.py`, trace and `/api/ingestion/summary`, 7 tests incl. a drift guard against the Java enum; the outbox reader and the `configured to be rejected` / `processing record missing` states are NOT built and are reported as not derivable). 5b not started. Read-only exploration of `dicom-listener` and `dosewatch-all` (SerphyLink, commons).
Satisfies requirement R10 (five ingestion states, discard reason, evidence label) of `docs/requirements.md`.

## 1. What already exists (found in source)

| Boundary | Where | What is recorded today | Persisted? |
| --- | --- | --- | --- |
| Association accepted / calling AET filter | `DicomListener` `ae.setAcceptedCallingAETitles(...)`; the C-STORE SCP is `com.ge.hc.dosewatch.services.doselink.dicom.services.scp.CStoreSCP`, an **external artifact not in this workspace** | Unknown calling AETs are refused by the DICOM stack before DoseWatch code runs | No DoseWatch event |
| Listener storage watermark | `DicomStorageProducer.verifyStorageRemaining` throws `DicomJMSStorageException`; WARN "Out of resources, not enough space remaining" | A log line; the object is refused (out of resources) | Log only |
| Object / association queued | `OutboxOnStoreDicomEventCallback.produceDicomMessageTask` -> outbox event `OBJECT` or `ASSOCIATION` (`studyInstanceUids`, `associationUid`, `callingAet`, `state` PENDING/PUBLISHED, `retryCount`) | Yes, outbox store (`JooqOutboxRepository`) | **Yes**, readable with `GET /api/outbox/events` and statistics |
| Association completeness / cleanup | `SerphyLink DicomAssociationMessagesConsumer`: `ASSOCIATION_WONT_BE_STORED` (SL_CONSUMERS_A008), `TOO_MANY_OBJECTS_STORED_IN_DB_CLEANING` (A062), duplicate cleanup (`cleanDuplicateDicomObjectsInDatabase`), skipped creation when Dicom Data Requests match | Log lines; duplicate rows are **deleted**, so the evidence is lost | Log only |
| Message processing outcome | `dicom_message.PROCESSING_STAGE` / `PROCESSING_RETURN_CODE` (`ProcessingReturnCode`): `PROCESSED_BY_TRANSLATOR`; `IGNORED_MPPS`, `IGNORED_SERIES_NUMBER`, `IGNORED_DUPLICATED_DICOM_OBJECT`, `IGNORED_BY_AO`, `IGNORED_BY_PROCESSING`, `IGNORED_OVERALL_INCLUSION`; `ERROR_NO_AE`, `ERROR_TOO_MANY_AE`, `ERROR_NO_TRANSLATOR_DEFINED`, `ERROR_TRANSLATOR`, `ERROR_ESB`, ...; `WAITING_*` / `PROCESSING_*` | Yes, database columns | **Yes**; DWTrace already selects both columns in `study_snapshot` but shows raw codes |

## 2. Key insight
Most discard reasons are **already persisted** as `ProcessingReturnCode` enums and the listener outbox is already a queryable event store. A large share of R10 needs **no Java change**: decode what exists, label it honestly, and read the outbox. Java events are only needed for the gaps: refusals before enqueue and rows deleted during cleanup.

## 3. Proposed work, in two parts

### 5a. DWTrace only (no Java; testable here) - recommended first
1. `app/ingestion.py`: map each `PROCESSING_STAGE` / `PROCESSING_RETURN_CODE` to exactly one of the five states from R10, with the reason text:
   - **Confirmed accepted**: `PROCESSED_BY_TRANSLATOR`, `PROCESSED_BY_AO`.
   - **Confirmed discarded**: all `IGNORED_*` (reason = the enum, e.g. "duplicated DICOM object", "series number ignored", "included in other messages").
   - **Configured to be rejected**: from the dictionary (series-number/SOP rules, `series_match_criterion`) when no row confirms it.
   - **Processing record missing**: outbox says PUBLISHED for a study but no `dicom_message` row exists.
   - **Status unknown**: everything else, including `WAITING_*` / `PROCESSING_*` and `ERROR_*` shown separately as **errored** detail. A missing downstream record is never shown as discarded.
2. Listener outbox reader: `OUTBOX_URL` setting; call `GET /api/outbox/events?studyInstanceUid=` (bounded `_count`), show received time, calling AET, state, `retryCount`, and the PENDING-vs-PUBLISHED gap (stuck events). Read-only, bounded, optional; Unknown when not configured.
3. Study trace: per-message `ingestion` block (state, reason, return code, outbox state, evidence label), and an aggregate in the database overview (counts by state, never collapsed into one "ingested" flag).
4. Tests: every return code maps to a state (guard against new enum values: unmapped -> Unknown), missing-row case, outbox unreachable, no raw identifiers in output.

Done when: every message in a study shows one of the five states plus an evidence label; unknown enum values degrade to Unknown.

### 5b. Java events for the real gaps (needs your approval; same pattern as steps 1-2)
Reuse the tag-trace sink design (flag off by default, bounded queue, JSON lines, hashed identifiers), but a separate event type `ingestion`:
- Listener, **storage-watermark refusal** (`DicomStorageProducer`): `{type:ingestion, outcome:rejected, reason:storage_watermark, calling_aet, study_ref}`.
- `DicomAssociationMessagesConsumer`: `association_wont_be_stored`, `duplicates_removed` (with counts and SOP refs, because the rows are deleted), `skipped_for_dicom_data_request`.
- Not possible from this workspace: **calling-AET and SOP-class refusals** happen inside the external `CStoreSCP` / dcm4che stack. Options: (a) get that artifact's source and add a hook there, (b) enable the stack's own association logging and parse it in DWTrace, (c) accept "Unknown" for pre-enqueue refusals. Recommend (c) until the artifact is available, stated plainly in the UI.
- Module placement: the listener is a separate Spring Boot module (cannot depend on the translator module); the recorder would need either a copy of the small sink class or a shared tiny module (**decision needed**).
- Tests: JUnit 5 as before; listener tests include `DicomListenerTest`, which needs Docker/Artemis here, so only unit-level tests would run in this sandbox.

## 4. Risks and rollback
- 5a is read-only and additive; rollback is deleting the module.
- 5b touches an ingestion path: keep the flag check first, wrap in a catch-all, never block the C-STORE thread; the listener's SCP thread is more sensitive than the translator's.
- Enum drift: new `ProcessingReturnCode` values must default to Unknown, not "accepted".
- Outbox REST may be disabled (`@ConditionalOnJmsEnabled`) or secured (`WebEndpointSecurityConfigurerAdapter`); treat 401/404 as "not available".
- PHI: outbox events contain study UIDs and AETs; DWTrace hashes or hides them in customer view like elsewhere.

## 5. Decisions needed
- D5: Start with 5a only (recommended), then decide on 5b?
- D6: Outbox REST base URL and credentials policy for DWTrace (the endpoint is behind `WebEndpointSecurityConfigurerAdapter`); is a read-only service account acceptable?
- D7: For 5b, shared sink module vs copy into the listener?
- D8: Can you provide the `CStoreSCP` / DICOM stack source, or should pre-enqueue refusals stay Unknown?

## 6. Verification plan
5a: pytest (runs here). 5b: `mvn -o` unit tests for the new classes; listener integration tests need Docker/Artemis and must be run by you.
