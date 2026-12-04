# DWTrace product requirements

Updated: 2026-10-01

This document records the agreed product direction. Requirements marked planned or partial are not claims of current implementation. The current implementation is described in `../README.md`.

The expanded platform vision, seven intelligence layers, illustrative scenarios and leadership positioning are recorded in [DoseWatch Intelligence Platform product context](INTELLIGENCE_PRODUCT_CONTEXT.md). Read that context before further Intelligence Center implementation; its predictions and example schema are proposed, not verified capabilities.

## Product objective

For a selected DoseWatch database and study, explain the complete journey from ingestion to worklist results: which components ran, which DICOM tags or other inputs they consumed, which transformations and calculations occurred, and where each output was used. Provide both a customer-readable overview and source/runtime evidence for engineers. Support production investigation of an individual study as a delivery target.

DWTrace answers this at two levels, which must stay visibly distinct rather than merged into one generic tag catalogue:

- **System lineage (default, database-wide):** for any tag, translator, field, algorithm or worklist, what *can* happen across the connected database — independent of any one study. Supports both directions: tag → translator → field → algorithm → output → worklist, and worklist → output → calculation → field → translator → tag.
- **Study-level runtime (selected study):** out of everything the system could do, what *actually happened* for the selected study/series/message/processing attempt — actual ingestion outcome, actual translator, actual tags consumed, actual branches and values, actual stored results. Distinct processing attempts and recalculations are never merged into one artificial run.

A tag being present, configured or stored must never be shown as proof it was used; presence, mapping, attempted access, actual consumption, transformation, storage and downstream use are separate facts (see R03 and Evidence labels below).

## Evidence labels

Every lineage relationship or status shown in the UI carries one of these labels, so configured/static associations are never presented as observed execution:

- **Observed at runtime** — backed by a recorded execution/consumption event.
- **Verified in selected database** — confirmed by inspecting the actual stored row/value for the selection in scope.
- **Configured mapping** — declared in translator/algorithm configuration, not yet confirmed by execution.
- **Direct source-code dependency** — resolved from source (e.g. getter/field binding), not yet confirmed by execution.
- **Declared storage mapping** — a database column the source declares as a destination, not yet confirmed stored for this selection.
- **Inferred candidate** — a plausible match (e.g. name-based) pending resolved binding or runtime evidence.
- **Not available** — no evidence exists in the current sources for this selection.
- **Unknown** — evidence is insufficient to confirm or rule out the relationship; never rendered as a negative result.

## R01 — One dedicated tab per feature

Every substantial feature must have its own named tab. New features must not be buried inside an unrelated existing tab. Detail panels and dialogs may support a feature, but do not replace its primary tab.

| Tab | Purpose | Current coverage |
| --- | --- | --- |
| Database overview | Holistic picture of studies and processing in the selected database | Planned |
| Study flow | End-to-end graph and timeline for an individual study | Partial: source graph and persisted snapshots |
| Extracted fields | Translator rules, inheritance, formulas and destination fields | Available; runtime rule execution partial |
| Stored DICOM tags | Inspect retained payload attributes and sequences | Available with inspection limits |
| Algorithm explorer | Exact inputs, dependencies, formulas and outputs for every algorithm/version | Partial: 19 source families; some mappings are candidates |
| Study algorithms | Which algorithms ran for which study/series, and their outcomes | Planned; some stored results already visible in Study evidence |
| Tag usage | Tag frequency, rankings and consumers across study types and algorithms | Planned |
| Worklists & tools | DoseWatch components/tools and their role in each worklist and flow | Planned |
| Anonymization | Profile actions and observed removal/replacement where recorded | Partial: configured profiles |
| Configuration comparison | Source, deployed and historical rule differences | Partial: deployed comparison currently opens a dialog; dedicated tab required |
| Ask the evidence | Grounded explanations and optional LLM integrations | Available; production trace tools planned |

Database connection settings and shared filters remain globally accessible. Tabs preserve their own filters and selection during navigation. Switching databases clears database-specific study selections and cached observations across all tabs.

**Acceptance:** each listed feature is reachable through its own labelled tab; moving between Study flow, Study algorithms and Tag usage preserves the selected database and study where applicable.

## R02 — Holistic database and study views

Add a **Database overview** tab for the connected database, with study counts and breakdowns by modality, study type, device vendor/model, worklist and processing state. Include available algorithm results, trace coverage, missing evidence and recent failures. Support a time window, search, pagination and drilldown into a study.

For an individual study, **Study flow** must combine identifiers, device, ingestion messages, translators, extracted fields, integration steps, calculations, storage targets, worklists and associated services in one connected view. Provide a timeline as well as the graph. Expand study → series → message/instance → processing attempt without merging distinct runs.

“Study type” must identify its source classification: modality, DoseWatch study subtype, or configured protocol/workflow. These classifications are distinct; do not infer a clinical diagnosis from a modality or protocol label.

**Acceptance:** choosing a database shows its study overview; opening a study displays its available flow and links into the relevant algorithm, tag and worklist tabs. Unavailable or partially collected data is labelled, and totals expose their time window and coverage.

## R03 — Tags by study type and algorithm

Show the relationship:

`study type / device → message → translator → source tag or SR concept → model field → algorithm input → calculation output → worklist or downstream consumer`

Support both directions: select a tag to find its consumers, or select a study type/algorithm to find its input tags. Include standard tags, vendor-private tags with their private creator, nested sequence paths and item identity, SR concept codes/paths, VR, units, and transformation formulas.

Separate these facts: a tag is present in a payload; a translator defines a mapping; a step attempted to read it; a step actually consumed its value; a step removed or replaced it. A present attribute is not automatically a used input.

Include non-DICOM inputs such as configuration, manual entry, reference tables, pixel data and upstream calculated values. For derived inputs, expand their provenance back to the available original sources rather than assigning an invented single DICOM tag.

**Acceptance:** each displayed dependency has a source/rule or execution reference and an evidence label. Users can follow a field through inheritance and formulas and identify vendor-specific alternatives and fallbacks.

## R04 — Tag usage rankings, ascending by default

Add a **Tag usage** tab with a sortable frequency table. Default ordering is **usage count ascending**, with tag/path as a stable tie-breaker, so the most used tags appear at the end. Also offer descending order. When a user requests the “top N most used tags”, first select the N highest counts, then display that subset in the chosen order, including ascending.

Default runtime metric: the number of distinct studies in which at least one processing step demonstrably consumed the tag within the selected window. Provide separately labelled metrics for consumption events, algorithm runs, studies containing the tag, and configured mapping references. Source-reference counts must never be presented as actual production usage.

Columns include tag/keyword or SR concept, vendor/private creator, full path, usage count, metric, study count, study types, consuming algorithms/components, time window, and evidence coverage. Permit filtering by database, modality, vendor/model, study type, algorithm, worklist and time range.

Count each runtime event once by its event ID; retries are distinct processing attempts but duplicate event deliveries do not inflate counts. Repeated uses within one study count once under the default distinct-study metric. Unknown consumption is not zero. Comparisons must state the number of traced/eligible studies and any sampling or retention limits.

**Acceptance:** ascending/descending and top-N behavior are deterministic; changing the metric changes both counts and labels; a count drills down to its supporting studies, steps or rule references.

## R05 — Exact algorithm input and calculation lineage

Expand **Algorithm explorer** to cover the complete inventoried algorithm and version set, including Duke, other organ-dose methods, NM organ dose, skin dose map, SSDE, water equivalent, image quality, localizer processing and other discovered calculations.

For each method/version, identify entry point, triggering conditions, eligibility checks, direct and transitive inputs, required/optional values, fallback selection, transforms, units, reference/configuration dependencies, outputs and downstream consumers. Preserve the actual deployed build and rule versions.

Exact tag attribution requires resolved input bindings or runtime reads. Current getter-name matches remain candidates until receiver types and data flow are resolved or supported by execution evidence. A source inventory entry is not proof of an exhaustive algorithm input set.

**Acceptance:** a method can be expanded into each calculation step and its input provenance. Unresolved inputs and branches are explicit. Version-specific mappings are inspectable and have evidence; no algorithm is labelled fully mapped while known input paths remain unresolved.

## R06 — Which algorithms computed for which studies

Add a **Study algorithms** tab supporting a selected study and a searchable cross-study view. Show algorithm/method/version, study/series, execution attempt, trigger, start/end time, status, input availability, selected branch, output/result reference and skip/failure reason.

Use recorded states such as queued, running, completed, skipped and failed only when supported by events. A persisted result without a corresponding execution event is labelled “result stored; execution details unavailable”. Missing results remain unconfirmed unless a skip/failure event supplies the reason. Preserve multiple runs and recalculations.

**Acceptance:** a user can determine which algorithms are known to have completed for a study, inspect their results and input tags, and distinguish them from eligible/configured algorithms whose execution is unconfirmed. Each run links back to Study flow.

## R07 — DoseWatch tools, worklists and flows

Add a **Worklists & tools** tab inventorying the services, translators, calculation engines, libraries and other processing components used by DoseWatch. Here “tool” means a DoseWatch processing component; optional LLM tool calls are a separately labelled integration category.

For each worklist/flow, show its source-backed component relationships, entry triggers, upstream/downstream services, queues/events where identifiable, data inputs, produced fields/results and the displayed worklist fields that consume them. Enumerate worklists from the deployed/source inventory rather than assuming every calculation feeds every worklist.

Support worklist → component → algorithm → tags and component → affected worklists/flows navigation. Overlay study-specific component executions when events exist. Keep configured participation distinct from observed participation.

**Acceptance:** a user can select a worklist, see which DoseWatch tools contribute to it and what each does, then follow a displayed field to its algorithm/input evidence and selected study execution where available.

## R08 — Shared sidebar vendor and device filters

Retain the modality filter and add a **Device vendor** filter in the left sidebar. Support a device/model filter alongside it. Combine these filters with text search and the selected database; show the active scope and matching counts.

Use translator manufacturer metadata for source views and actual device/manufacturer relationships for study views. Normalize vendor aliases for grouping while preserving raw source values and provenance. Provide explicit Generic/all-vendor and Unknown categories; parent/generic mappings needed by a selected vendor remain discoverable.

Shared filters apply to relevant tabs, including translators, database overview, algorithms, tag usage and worklists. Each tab states how the filter applies. Do not silently reassign or hide the selected study when it falls outside a filter; identify the mismatch and let the user clear the selection or filters.

**Acceptance:** modality and vendor intersect correctly; model choices narrow with vendor selection; counts update; generic inherited rules remain inspectable; missing manufacturer data is visible as Unknown.

## R10 — DICOM ingestion and discard evidence

Add ingestion/discard status to **Database overview** (aggregate) and **Study flow** (per study): objects received, accepted, rejected, filtered, duplicate, unsupported, and objects with incomplete evidence. Per object, show study/series/SOP instance UID, SOP class, modality, source AE, device, received time, processing attempt, ingestion status, discard reason, the responsible validation/filtering rule and component, and whether pixel data/metadata were retained.

Use exactly five ingestion states, never collapsed into a single "ingested" flag: confirmed accepted, confirmed discarded, configured to be rejected (declared in rules, not yet confirmed as applied), processing record missing, and status unknown. A missing downstream record must never be displayed as discarded or failed — use "status unknown" instead.

**Acceptance:** every object counted in an ingestion summary can be drilled into its object-level detail and carries one of the five ingestion states plus an evidence label; a missing record is distinguishable from a confirmed discard.

## R11 — Translator selection evidence

For a study/series/message, **Study flow** must show the translator actually selected (or applied) alongside its version, selection time, and the matching conditions (device vendor/model, modality, source AE, SOP class) and configuration rule that matched. Also list competing candidate translators considered and their rejection reasons, and whether a default/fallback translator was used.

If the actual applied translator cannot be established from available evidence, the UI must show "translator selection unresolved" rather than defaulting to the first configured match, and list only the relevant candidates with the reason resolution failed.

**Acceptance:** a selected translator always shows its matching rule and evidence label; an unresolved selection is explicit and never silently defaults to a candidate.

## R12 — Multi-database and multi-study comparison

Support multiple saved database connections in the sidebar with an active-database indicator, connectivity/schema status, and switching that clears database-specific cached observations and invalid study selections while preserving valid global filters. Every page states its active database; values from different databases are never combined without labelling their source.

Support selecting multiple studies for side-by-side comparison of ingestion outcome, discard reasons, translator selected, tags consumed vs missing, algorithms executed, branches/fallbacks used, results, storage and worklist output differences — e.g. same modality/different device, same device/different protocol, same Study Instance UID across databases, successful vs failed computation, or differing translator/algorithm versions.

**Acceptance:** switching the active database never mixes stale per-database state into the new selection; a multi-study comparison labels every differing field with its source database/study.

## R13 — Production tracing of an individual study

Production use is a required target, beyond the current local prototype. Instrument the actual ingestion, filtering, translator, integration, calculation and downstream delivery boundaries. Persist a correlated event for each step/attempt with database/installation identity, study/series/message/instance IDs, algorithm/component version, rule ID/version, input provenance, outputs, trigger, status, timestamps and reason.

Record tag consumption at the point of use, including the source path and selected fallback. Record removal/replacement at the boundary where it happens. Historical discarded tags cannot be reconstructed solely from the retained payload. Existing studies without these events must expose their reduced evidence coverage.

Required operating properties:

- Correlate asynchronous services, retries and recalculations; tolerate out-of-order and duplicate events.
- Write trace data to a separate store. Use bounded read-only queries against DoseWatch, with replica support and an agreed production load budget.
- Buffer telemetry asynchronously; trace collection failures must not block or change DoseWatch processing.
- Support authentication, database/facility-scoped access, protected credentials, access auditing, configurable retention and controlled visibility of identifying values.
- Prefer metadata and local value references when full values are unnecessary; define approved handling for any values sent to an LLM.
- Version the trace schema, algorithm inventory and configuration snapshots. Expose collector health and coverage gaps.

**Acceptance:** an instrumented representative study can be followed through every participating step to a result and downstream consumer, with exact observed input provenance. Replayed event delivery does not duplicate counts. Collector failure leaves DoseWatch processing unaffected. Studies without sufficient telemetry are never presented as fully traced.

## Delivery order and completion evidence

| Increment | Scope | Completion evidence |
| --- | --- | --- |
| 1 | Shared vendor/model filters; dedicated database overview, tag usage, study algorithms and worklists tabs | Navigation and scope checks; bounded database reads; source vs observed labels |
| 2 | Worklist/component inventory; source input binding and algorithm coverage expansion; ingestion/discard evidence and translator-selection evidence (R10, R11) | Reviewed method/field/worklist evidence and explicit unresolved paths; five-state ingestion status and translator candidate/rejection reasons visible per study |
| 3 | Instrumented study trace pilot spanning ingestion → translator → calculation → consumer; multi-database/multi-study comparison (R12) | Recorded step events, exact input bindings, versioned outputs and retry/skip cases; comparisons label every value's source database/study |
| 4 | Production deployment and trace aggregation | Access, load, failure-isolation, retention and event-deduplication validation |

The list of methods/worklists and production performance limits will be established from the deployed inventory and pilot measurements. Documenting these requirements does not mark these increments implemented.


## Customer and developer presentation / database questions

- Customer profile: input tags, processing purpose, model destination, declared storage columns, computation level and available persisted observations.
- Dev + Customer profile: customer content plus inline expandable source snippets, formulas, parser controls, evidence file/line and unresolved details. Profiles are presentation preferences, not authorization roles.
- Prepared customer questions cover tag inventory, algorithm inputs, selected-study stored results, storage lookup, ObjectiveIQ/noise, GST/media, pixel spacing and missing-result investigation.
- A local MCP endpoint and the in-app LLM share bounded read-only query tools. Database results enter model context only through enabled database tools. External MCP clients authenticate using the running app's bearer token.
- Complete historical per-tag execution, complete cross-service coverage and production authentication remain separate work. Static associations must never be presented as observed execution.
