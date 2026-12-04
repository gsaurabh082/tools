# DWTrace architecture and delivery direction

The feature requirements and acceptance criteria are maintained in [requirements.md](requirements.md). They include a dedicated tab per feature, holistic database/study views, tag usage rankings, exact algorithm provenance, study execution records, worklist/tool relationships and shared vendor/model filters.

## Product purpose

DWTrace explains how a DoseWatch study becomes clinical data and calculation outputs. A customer-facing walkthrough starts with a study identifier, expands the translators that handled its messages, follows source attributes into model fields, and inspects the calculations that consume those fields. Engineering users can inspect formulas and source evidence. Leadership can see a grounded GenAI assistant answering questions over the same evidence graph.

The useful AI capability is explanation and investigation with citations: “Where did this value come from?”, “What would a missing tag affect?”, and “Why is a result unavailable?”. Deterministic rule extraction and runtime observations remain the evidence layer.

## Current components

| Component | Role |
| --- | --- |
| `app/sql_catalog.py` | Parses selected MySQL INSERT statements as data; resolves effective translator fields |
| `app/source_evidence.py` | Resolves source entry points and extracts `@AppliesTo` / `@Target` model bindings |
| `app/database.py` | Executes fixed, bounded, parameterized read-only database queries; validates and switches runtime connection settings |
| `app/algorithm_catalog.py` | Inventories calculation families, indexes named DICOM references and model getter candidates, and connects them to dictionary definitions |
| `launch.py` | Reserves an OS-assigned free loopback port and passes the same socket to Uvicorn |
| `app/dicom_inspector.py` | Inspects stored DICOM snapshots and parses de-identification profiles |
| `app/graph.py` | Produces overview and field-dependency graphs with explicit edge types |
| `app/assistant.py` | Retrieves evidence; optionally sends source-only context to a configured model |
| `app/main.py` | FastAPI routes and local static UI |
| `static/` | Dependency-free browser UI, graph, tables and evidence inspector |

## Trace model for the next increment

Keep definitions and observations separate. A graph node definition describes a translator, mapping rule, field, algorithm or storage target. An observed span describes a particular execution of that definition. Multiple messages and recalculations can exist for one study.

Suggested event fields:

```json
{
  "event_id": "unique-id-for-delivery-deduplication",
  "installation_id": "database-or-installation-identifier",
  "trace_id": "study-trace-identifier",
  "span_id": "step-execution-identifier",
  "parent_span_id": "upstream-step-identifier",
  "study_database_id": 105,
  "study_instance_uid": "local identifier",
  "message_id": 1304,
  "series_id": null,
  "attempt_id": "processing-attempt-identifier",
  "component_id": "originating-service-or-tool",
  "algorithm_id": "method-identifier-if-applicable",
  "worklist_id": "downstream-worklist-if-known",
  "step_type": "translator_mapping",
  "definition_id": "translator-code:element-id",
  "definition_version": "build / rule snapshot hash",
  "trigger": "message_received",
  "state": "completed | skipped | failed",
  "inputs": [{"path": "DICOM path", "present": true, "consumed": true, "rule_id": "selected-rule", "value_ref": "local evidence reference"}],
  "outputs": [{"field": "model property", "unit": "declared unit", "value_ref": "local evidence reference"}],
  "reason": "branch or failure reason",
  "started_at": "timestamp",
  "finished_at": "timestamp"
}
```

Store trace events outside the operational DoseWatch tables. Prefer an append-only event store and versioned rule index. Keep patient values local and independently access-controlled; record references or presence markers when the explanation does not require values. Capture trigger and skip reasons in the originating service rather than infer them from null result columns.

Tag usage aggregates must distinguish observed consumption, payload presence and configured references. Default runtime frequency is distinct studies with observed consumption in the selected window, sorted ascending; event IDs prevent duplicate delivery from inflating counts. Exact algorithm lineage requires resolved input bindings or point-of-use events. Getter-name matches remain candidates.

## Graph behavior

The overview should stay readable and expand on demand. At the source level, group objects by message/series and then translator. At field level, show the exact tag or SR path, transformation, reference/control scope, entity target, algorithm consumer and result. Multiple translators and repeated events remain distinct even when they share a field name.

Edge types should distinguish a configured mapping, source dependency, observed execution, inferred candidate and unknown connection. In the current app, overview integration edges are deliberately labelled as overview relationships and are not claimed to be complete persistence traces.

## GenAI extensions

Expose bounded evidence tools and require the assistant to cite returned record IDs. Do not permit arbitrary database queries generated by a model. Useful next tools include upstream lineage, downstream impact, missing prerequisites, source/configuration drift and study comparison. Summaries should report the evidence level and explicitly name gaps.

Before enabling explanations of individual patient values, add the intended authentication, authorization and data-handling policy. The current optional model integration receives source context and the user's question only.

## First demonstration acceptance criteria

- A real study resolves without modifying DoseWatch.
- Its recorded translator codes are visible.
- A field opens its dictionary rule, inheritance and model target evidence.
- Algorithm prerequisites and source entry points are inspectable.
- Stored result observations remain distinct from inferred execution.
- Extraction and anonymization are separate, visible concepts.
- Configuration drift is reviewable.
- An AI explanation can cite the same evidence a human can inspect.
