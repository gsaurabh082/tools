# Scoped investigation prototype

The four named demonstration databases use simulated events. The persistent banner identifies them. Existing saved DoseWatch connections are also available in the manager; connected searches use read-only transactions and preserve database identity. Their missing runtime data is **Unknown**.

## Walkthrough

1. Open the header database manager. Select EU and US, then apply the scope.
2. Open **Multi-Study Comparison**, search, and select `SIM-ST-100` in both databases. It shares the same synthetic UID.
3. The US fixture lacks RescaleSlope. Compare the skipped Water Equivalent / SSDE executions, then open **Tag Comparison** and click a cell. A configured mapping can exist even when its input is absent.
4. Switch to **Tag Usage Across Studies**. Change the header metric to compare presence, storage, consumption events or distinct configured references.
5. Add the legacy demonstration database to see unavailable discard fields and unknown runtime consumption.
6. Generate a report in **Reports**. Preview Customer or Technical View and export PDF, XLSX or CSV. Customer exports omit identifiers, hostnames, credentials, SQL and source file paths. Print and copy-summary actions are available.
7. In **Ask DWTrace**, choose a prepared question. Preview the plan before running approved tools. Open a supporting screen from the answer; database, study, tag and date scope are retained.

## Local model and MCP

Configure a local OpenAI-compatible server through **Ask DWTrace → Configure local LLM / MCP**. Model discovery, testing and MCP client configuration use the existing settings panel.

The scoped question route selects approved tools, validates scope, retrieves evidence, then optionally asks the local model to explain it. Its inference endpoint must be loopback. The model never receives a database connection or executes SQL. Without a model, prepared evidence responses remain available.

The MCP tool inventory includes database metadata, study search and flow, ingestion, discard, stored and consumed tags, translator selection, algorithm evidence, worklist lineage, comparisons and report generation. Results include source identity, evidence, bounds and navigation targets. MCP clients require the existing bearer token, which changes on restart.

## Connections and limits

Connection metadata is persisted in `data/investigation_connections.json`. Newly entered passwords remain in server memory only. `env:VARIABLE` secret references can survive a service restart. Existing saved connections retain their earlier secret-storage behavior. Secrets are never returned in connection API responses.

The manager supports MySQL and MariaDB, optional TLS, certificate/hostname verification and mandatory read-only mode. A simulated connection test does not contact its host. Connected tests perform a read-only study count.

Scopes allow up to 10 databases, 20 selected studies and 100 returned studies. Search values are bound parameters. Date, modality and identifier filters are checked against each schema. Unsupported filters produce a schema-mapping message. Returned counts describe bounded query results; failed reads do not establish zero studies.

Reports are server-memory snapshots (up to 30); regenerate a preview after a restart. Runtime comparison fixtures are synthetic, not collected DoseWatch telemetry. Connected study searches currently do not inspect DICOM payloads or provide tag-consumption, discard, execution or worklist events. Production tracing requires those event sources and schema adapters.
