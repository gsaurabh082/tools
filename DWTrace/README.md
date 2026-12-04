# DWTrace

A local FastAPI workspace for explaining DoseWatch data lineage. `dosewatch-all` and `Dictionaries` are source inputs; application development stays in this directory.

The product requirements, planned feature tabs, vendor filters, usage rankings and production tracing acceptance criteria are recorded in [docs/requirements.md](docs/requirements.md). That document separates requested capabilities from current implementation.

Double-click `run.bat`, or run `./run.ps1` from PowerShell. Startup reserves an unused loopback port assigned by the operating system, prints the URL, and opens it in your default browser. It never takes over an occupied port. The current URL and process ID are also recorded in `data/server.json`. Use `./run.ps1 -NoBrowser` to skip opening a browser. API documentation is at `/docs` on the assigned URL.

## What works

- Source catalogue: 455 translators, 10,463 translator rules and 1,119 dictionary paths in the current local snapshot. These counts are computed, not hardcoded.
- Child-to-parent inheritance, including parent ID zero, with field ownership and overrides.
- DICOM paths, SR concept paths, formulas, formula dependencies, reference/control elements, repetition, cumulative handling and VR overrides.
- 725 source annotations connecting translator field names to DoseWatch entity properties.
- An interactive SVG network with source evidence, field drilldown, pan/zoom and study observations.
- **Algorithm explorer**: 19 calculation families discovered in the current checkout, with source tag references, model getter reads, candidate translator field paths, and evidence. Filter by tag/field and choose all defining translators or the selected translator’s effective rules.
- **Database connection** form: enter host, port, schema, username and password; test the connection and switch after validation.
- Exact lookup by database study ID, DICOM Study ID or Study Instance UID. The identifier field suggests recent studies on focus and searches UID/DICOM Study ID prefixes as you type. Numeric database IDs use exact lookup. Auto mode checks all three identifiers and offers a chooser for ambiguous matches. Switching identifier type fills the selected study’s corresponding value.
- Read-only study/series/message snapshots and stored CT, Duke organ dose, water equivalent and XA results.
- Four prepared customer answers for what arrived, what it is used for, where it is stored and what evidence is missing. They work without an LLM and distinguish indexed rules from observed study records.
- Inspection of gzip-compressed stored DICOM headers and sequences. Identifying fields are hidden by default; values can be shown explicitly. Pixel bytes are omitted.
- **Whole-study tag trace** (Stored DICOM tags → *Trace whole study*, `GET /api/studies/{id}/trace`): joins every retained message's attributes to its own translator's effective rules, reporting all rules per tag with their role (extracted / control / reference / formula input), algorithm references, declared storage columns, and configured rules whose tag is absent from the payloads. Evidence is configured/stored, never runtime consumption; inspects at most 25 messages and reports truncation.
- **Translator selection evidence** (`GET /api/translator-selection`, and per message in the study trace): parses `translator_configuration.sql` and the device tables (`sdm_dcm_mapping`, `supported_device_model`, `manufacturer`, `series_match_criterion`, `series_image_filter`) and reports the configured candidate translators for a device model, modality and data type. It says *Unresolved* when several translators match, because integration mode and software version are not stored per message, and flags a recorded translator that is not among the candidates. `@Translator Switch/List/Image List` directives that can redirect or add translators are listed per message, not replayed.
- **Log index** (`GET /api/logs?q=&level=`): indexes every logger call in `dosewatch-all` and `dicom-listener` (about 6,000 statements, built on first use). The study trace links each tag to log statements that name its field or tag. These are statements that can be emitted, with class, line and level, for grepping the real server log; not captured output.
- **Runtime tracing agent** (`agent/`, see `agent/README.md`): a Java agent attached with `-javaagent` that records which tags DoseWatch actually reads and the ingestion decisions it makes, without changing any DoseWatch code. Tags read at runtime show **Observed at runtime** (reads, found, empty), tags in a traced study with no read show **No read event recorded**, and studies with no events stay **Unknown**, never zero; reads of tags absent from the retained payloads are listed separately. Ingestion decisions (refusals at the storage watermark, dropped pixel data, filtered associations, duplicates removed, deferrals, created messages with expected/stored/missing counts, skipped data requests) appear per study and in `GET /api/events/coverage`. `GET /api/agent/setup` returns the exact `-javaagent` options, creates the events directory and a shared salt on first use, and reports whether the jar is built. Values are never recorded; identifiers are salted hashes.
- **Ingestion outcome** (`GET /api/ingestion/summary`, and per message plus an aggregate in the study trace): decodes the stored `PROCESSING_STAGE` / `PROCESSING_RETURN_CODE` into the requirement R10 states. *Confirmed accepted* is a processed message; *Confirmed discarded* is any `IGNORED_*` code with its reason (duplicate object, ignored series number, advanced operations, overall inclusion, ...); errors and in-progress messages are *Status unknown* with their own category, never called discarded. *Configured to be rejected* and *Processing record missing* are reported as not derivable from this database (they need the listener outbox). Objects refused before they were queued leave no row and are not counted. A test compares the mapping with the Java `ProcessingReturnCode` source so a new code cannot silently become accepted or discarded.
- Live export anonymization profiles, with separate keep/remove/clean/replace/UID actions and configured facility keys.
- Comparison of current deployed translator configuration against the local dictionary snapshot.
- Local evidence search, prepared customer answers and optional LLM explanations with citations.

## Run on another machine

Use Python 3.12 or later:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit the local .env with source paths and connection settings.
.\run.ps1
```

The existing `.env` contains the initial connection supplied for this workspace. **Database connection** in the app header lets you test and switch databases without restarting. Form changes stay in memory for this service instance; a restart returns to `.env`. Leaving the password blank retains it only when host, port and username match the current connection. A failed test or switch preserves the active connection. Changing connections clears the displayed study, raw tags and anonymization profiles. It is ignored by Git and is never served by the app. All database connections use `SET SESSION TRANSACTION READ ONLY`, bound parameters, fixed query shapes, and rollback on close. The server binds to loopback and accepts localhost hostnames. This is a local development tool; authentication and deployment controls are not implemented.

The database adapter targets the inspected MariaDB/MySQL `serphydose` schema. Configure `DWTRACE_DB_NAME` if needed. Queries may need adaptation for another DoseWatch schema version. Source browsing works without database access.

## Suggested demonstration

1. Open **Recent studies** and choose a CT study. Database ID `105` was present during development.
2. Inspect the translators recorded for that study using the selector above the graph.
3. Search the mapping table for `Mean CTDIvol` and click the field. Follow its SR path through the mapping and model targets to the documented Duke dependency.
4. Open the evidence links to see the SQL rule and Java annotations/algorithm entry points.
5. Open **Study evidence** for actual stored message states and result values. An absent result remains **unconfirmed**.
6. Open **Stored DICOM tags**, choose a message and inspect it. The extracted-fields table can display matching stored source values. Scoped/reference rules and formulas are not replayed.
7. Load **Anonymization** profiles and compare keep/remove/replace actions. A configured profile is not proof of an export execution.
8. Use **Compare deployed** to identify differences between the checkout and current database rules.
9. Ask a question in **Ask the evidence**. Local search works immediately; a configured LLM can synthesize an explanation.

## LLM integration

Open the **Local LLM** tab. **Find local servers** checks common LM Studio, Ollama, Jan, vLLM and LocalAI endpoints. You can also select a preset or enter a custom API base URL. Load a model, choose **Tool calling** or **Evidence summary**, test it and save. Tool calling requires chat-completions function-calling support; evidence-summary mode uses prepared evidence without tools. Both modes require a compatible chat-completions endpoint.

The endpoint, model and timeout can be remembered in the ignored `data/llm.json` file. API keys entered in the UI stay in memory only. A connection test sends only a short test prompt. No local model or inference server is installed automatically.

Alternatively, provide initial environment settings in `.env` and restart:

```dotenv
DWTRACE_LLM_BASE_URL=http://127.0.0.1:1234/v1
DWTRACE_LLM_MODEL=your-model-name
DWTRACE_LLM_API_KEY=
```

The adapter uses an OpenAI-compatible `/chat/completions` protocol. Both local and remote compatible providers can be configured. It runs only when **Use configured LLM** is selected. Evidence-summary mode sends indexed source evidence and prepared answers; a selected study snapshot is included only when **Allow database access** is enabled. Tool mode can retrieve database rows only with that same explicit opt-in. Credentials and raw DICOM payloads are never added to model context. Source confidentiality should guide your endpoint choice. MCP clients continue to use the existing read-only database tools, subject to the client/server APIs they support.

`GET /api/tools` lists read-only REST contracts for future agent integrations: translator search, rules, field lineage, source evidence and algorithm descriptions. There is no arbitrary SQL execution tool. The current integration is REST, not an MCP server, and model answers still need review against their citations.

## Investigate tab

The **Investigate** tab (sidebar, or the tab strip) is the guided way in. Deep links work: `#investigate/<study id>` and `#investigate/demo`.

| Mode | What it gives you | API |
| --- | --- | --- |
| Study | Ranked **findings** (what to look at first, why, and the next step), summary tiles, a **why is this missing** box (rule, payload, runtime read, calculations, storage and a conclusion), a filterable tag table, messages with ingestion outcome and translator selection, observed ingestion decisions | `GET /api/investigate/{id}/trace`, `/why?q=` |
| Tag impact | Translators (including children that inherit the rule), fields, calculation families, storage columns, log statements and runtime reads reached by a tag or field, across all translators | `GET /api/investigate/impact?q=` |
| Compare | The differences between two studies: translators, ingestion outcomes, tags, rules, runtime evidence | `GET /api/investigate/compare?a=&b=` |
| Setup check | Traffic-light checks of dictionary, source, log index, database, agent, events and salt, each with the fix; the `-javaagent` options with copy buttons | `GET /api/investigate/diagnostics` |
| Demo | **Try the demo study**: synthetic, needs no database; a real CT translator from your dictionary, a synthetic DICOM file, synthetic runtime events and processing states | `GET /api/investigate/demo/trace` |

Exports for a study (`GET /api/investigate/{id|demo}/export?format=csv|md|html|json&audience=technical|customer`): CSV (formula-injection safe), a Markdown note for a ticket, a standalone HTML report, JSON. The customer audience omits study identifiers. Attribute values are never included in investigation results or exports.

Behaviour worth knowing: when a message records no translator, rules are matched with the study's translator and the findings say so; a study with no stored messages is reported as such, never as fine; results are cached for 60 seconds per study.

## Runtime tracing quick start

```powershell
cd agent; ./build.ps1                  # builds and tests the agent, copies agent\dist\dwtrace-agent.jar
.\run.ps1                              # start DWTrace, then open GET /api/agent/setup for the JVM options
```

1. Add the printed `-javaagent:...` option to the JVM of the DoseWatch translator/SerphyLink (WildFly `JAVA_OPTS`) and of the dicom-listener.
2. Restart those JVMs and process a study. Each instrumented class is announced on stderr (`[dwtrace-agent] instrumented ...`).
3. Open the study, **Stored DICOM tags → Trace whole study**: the *Runtime*, *Observed ingestion decisions* and ingestion sections fill in.
4. `GET /api/events/coverage` shows file and event counts, duplicates ignored and the time range.

Settings (all optional): `DWTRACE_EVENTS_DIR` (default `data/events`), `DWTRACE_EVENTS_SALT` (default: generated once in `data/trace.salt`).
The agent and DWTrace must share the salt and the events directory (copy or mount it if they run on different machines).

## Evidence boundaries

| Evidence | What it establishes | What it does not establish |
| --- | --- | --- |
| Dictionary INSERT rule | Configured path, formula and inheritance | Which branch executed or whether a tag was present |
| FieldMapping annotation | Explicit destination model property | Full persistence or downstream call chain |
| Java source excerpt | Curated dependency, eligibility condition or trigger | Actual event timing or complete algorithm coverage |
| Database snapshot | Stored translator, message state or result | Historical rule version, discarded tags or full execution order |
| Stored DICOM | Attributes still present in that payload | The complete original inbound payload or earlier removals |
| De-identification profile | Configured export action | Proof that anonymization ran for this study |

Curated calculation coverage includes Duke V3, water equivalent / SSDE, and skin dose map entry points. The Algorithm explorer additionally indexes the listed computation source families (currently 19). Direct named tags are identified from code after excluding comments and strings. Model getter names are matched to FieldMapping properties to offer candidate dictionary paths; receiver types and transitive calls are not resolved, so these candidates are explicitly labelled. The file inventory exposes the scanned scope. Dynamic/numeric tag expressions and algorithms outside those directories require further indexing. The graph is a source-backed dependency view with observed snapshots, **not yet a complete runtime trace of every DoseWatch step**. LLM inference must not fill missing edges as facts.

DICOM inspection is bounded to 16 MB compressed / 32 MB expanded, 5,000 attributes and 20 nesting levels. Study snapshots cap messages and series at 500 and organ results at 1,000; truncation is reported. SR value matching uses literal concept paths; reference-relative rules, proprietary path syntax and translator formulas require the Java runtime to replay faithfully. Binary values and pixel data are not rendered.

## Development

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
\.venv\Scripts\python.exe -m pytest tests -q
node --check static/app.js
```

Ninety-one automated tests (the original twenty-four areas plus the trace, selection, log index, ingestion, runtime events, agent contract, setup and investigation features) cover SQL parsing, inheritance, graph references, source anchors/model targets, compressed DICOM inspection, identifier masking, profile actions, prepared customer answers, evidence-summary requests, local model discovery, API context boundaries, bounded connection retry, read-only transaction cleanup, connection switching, password isolation, random-port reservation and algorithm indexing. Run from the `DWTrace` directory; targeting `tests` avoids pytest collecting protected runtime-data directories.

## Next increments

1. Add runtime trace events at ingestion, translation, integration and computation boundaries. Capture study/series/message IDs, step IDs, parent span IDs, trigger, selected translator/version, input presence, selected rule, output units and skip/error reason.
2. Capture before/after metadata at actual filtering or anonymization boundaries. Historical removed tags cannot be recovered from the resulting payload alone.
3. Version source indexes and deployed configuration snapshots by build/commit and processing time.
4. Expand method and persistence links beyond FieldMapping annotations; add other modality algorithms and external computation services.
5. Add customer presentation mode, per-study comparison, tag impact analysis, and an evidence-grounded “why missing?” investigation.

See `docs/architecture.md` for the intended trace model and extension points.


## Customer and Dev + Customer views

The header profile switch is a presentation preference, not access control. Customer view explains tags, model destinations, source dependencies and stored results. Dev + Customer adds formulas, extraction controls, getter inventories and expandable source snippets with file/line citations. Tag usage combines dictionary definitions with algorithm associations; its declared table/column mappings come from explicit JPA annotations. Inherited properties, overrides and schema drift are not fully resolved. Tag frequency is ascending dictionary-definition count, not production execution frequency.

GST, GE Media integration and ObjectiveIQ persistence code are included in the source inventory. Direct named tag references and candidate getter matches remain distinct. Historical per-tag execution cannot be reconstructed merely from source or final results.

## Database MCP and local model tools

Open **Database MCP** to copy the current endpoint and bearer-token client configuration. DWTrace implements a stateless JSON Streamable HTTP endpoint at `/mcp`, with MCP 2025-11-25 / 2025-06-18 compatibility. Tokens change at restart; the launcher assigns a fresh free port. This server is intended for the local workstation, not unauthenticated production hosting.

Supported tools discover schema, describe columns, find studies, read study snapshots, retrieve filtered database rows, list algorithms, inspect tag usage and retrieve source evidence. Generic database reads require selected columns and equality filters, are capped at 50 rows, use read-only transactions, and exclude binary and credential/configuration-value fields. No model-provided SQL is executed. Query tools operate on the currently configured schema; external GST/ObjectiveIQ/media databases must be connected separately if not present there. Metadata listings are capped at 300 tables and tool context is bounded; truncation is explicit.

In **Ask the evidence**, select a prepared question, enable **Use configured LLM**, and enable **Allow database tools** when needed. The model must support chat-completions function calling. DWTrace dispatches the same tool registry used by the MCP server; the model endpoint itself does not need to implement MCP. Retrieved database values are sent to the configured model only when database tools are enabled. The selected study ID is also omitted from automatic context when those tools are disabled. Questions you type are always sent when using the model. Tool retrievals are displayed with numbered citations, and code snippets are available in Dev + Customer. A multi-tool question pins its database configuration for the duration of that question.

MCP transport reference: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports

These additions have not been exercised against a live tool-capable model or an external MCP client. No tests were run for this change.
