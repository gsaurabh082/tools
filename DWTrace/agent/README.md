# DWTrace agent

A Java agent that records, at run time, which DICOM tags DoseWatch actually reads and which ingestion decisions it makes.
It is attached with `-javaagent` and inserts small recording calls when DoseWatch classes load. **No DoseWatch source, build or
repository is modified**; everything lives in this folder.

## What it records (metadata only, never DICOM values)

| Event file | Source class (instrumented by name) | Event |
| --- | --- | --- |
| `tag-trace-*.jsonl` | `TranslatedDicomDataProducer` `getElement` (two forms), `getElementsIteration`, `getElements` | First resolution of a translator element per message: element, tag path, VR, source (tag, SR, formula), scope, found or empty, count, translator, hashed study and SOP references, message id |
| `ingestion-trace-*.jsonl` | SerphyLink `DicomAssociationMessagesConsumer` (`processAssociation`, `getStudyStateForRaw`, `cleanDuplicateDicomObjectsInDatabase`), `AbstractMessageConsumer.storeAndMoveToAdvancedOperations`, `DicomDataRequestModel.acknowledgeAssociation`, `DicomRawImageDAO.removeImage` | Deferred (incomplete/empty/pending), filtered out, duplicates removed (with count), message created (expected/stored/missing counts), skipped (data request completed) |
| same | dicom-listener `DicomStorageProducer` (`calculateStorageRemainingIn*`, `enoughSpaceForPixelData`) | Storage-watermark refusal, pixel data dropped |

Study, SOP and association identifiers are salted SHA-256 hashes unless `identifiers=true`. Cache hits are not events.
Redelivered decisions carry a `natural_key`; DWTrace counts each once.

## Build

```bash
./build.sh        # or: ./build.ps1   (JDK 17+, Maven; offline repo by default, MVN_OFFLINE=0 to download)
```

Runs 9 unit tests and 3 integration tests (a real child JVM with the built jar against stub classes that have the real class
names), then copies the jar to `dist/dwtrace-agent.jar`.

## Attach

DWTrace prints the exact options for your machine at `GET /api/agent/setup`. Shape:

```
-javaagent:<path>/dwtrace-agent.jar=tags=true;ingestion=true;dir=<events dir>;salt=<shared salt>
```

Arguments: `tags`, `ingestion` (both default off: with both false the agent installs nothing), `dir`, `salt`, `identifiers`,
`queue`, `maxBytes`, `verbose`. They are applied as system properties `dwtrace.trace.*`, so they can also be set with `-D`.

- **WildFly (translator and SerphyLink):** add the option to `JAVA_OPTS` in `standalone.conf`. The runtime classes are placed on the
  bootstrap class path, so JBoss Modules needs no extra system packages.
- **dicom-listener:** `java -javaagent:... -jar dicom-listener.jar`.

On start the agent prints one line per instrumented class on stderr, e.g. `[dwtrace-agent] instrumented ...TranslatedDicomDataProducer`.
JVMs also print `Sharing is only supported for boot loader classes ...`; it is harmless (`-Xshare:off` silences it).

## Safety

- Off by default; off means nothing is instrumented.
- Inserted code is wrapped (`suppress = Throwable`); a failure inside the agent never changes a DoseWatch result or stops startup.
- Writing is asynchronous through a bounded queue; a full queue drops and counts events; a failing writer disables tracing.
- If DoseWatch renames a traced method, that hook is simply not applied; the other hooks keep working.

## Verify against the real classes

```bash
tools/verify-real-classes.sh [path-to-dosewatch-all]
```

Compiles a small driver against the project's already compiled `DoseWatchTranslator` classes, runs the real
`TranslatedDicomDataProducer` with the agent attached and prints the events. Output goes to a temp folder, not the project.
