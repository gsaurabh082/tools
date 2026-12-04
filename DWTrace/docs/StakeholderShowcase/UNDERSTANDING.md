# DWTrace: your guide to presenting it

Measured and written 2026-10-30. Everything here is traceable to something in the repositories or in a test run; where it is a proposal or an intended use, it says so.

## What is in this folder

| File | Use |
| --- | --- |
| `DWTrace_Stakeholder_Deck.pptx` | 13 slides, about 20 minutes, speaker notes on every slide (GE HealthCare brand defaults: Compassion Purple, Calibri) |
| `DWTrace_Showcase.html` | Interactive page for a screen share or a link: today vs with DWTrace, a clickable journey, a "build up the evidence for one tag" demo, roles |
| `UNDERSTANDING.md` | This guide |
| `../../README.md` | Product README (how to run, the Investigate tab, the runtime agent) |
| `build/build_deck.py`, `build/check_deck.py` | Regenerate the deck (`python build_deck.py`) and run the layout and brand checks (`python check_deck.py`) |

Open the `.html` in any browser; it needs no internet. Change the wording in the build script, rerun, and the deck updates.

## The pitch in one breath

DoseWatch turns DICOM objects into dose results through many steps. **DWTrace lets anyone follow one study through those steps and see, for every tag, whether it was only configured, actually stored, or really read, with an explicit "Unknown" when nobody can tell.**

## The problem, in plain words

Think of parcel tracking. To know what happened to a parcel you would otherwise read the shipping policy, the warehouse rulebook, the delivery receipts and the courier's scan history, and reconcile them yourself. DoseWatch has the same four layers:

| Parcel analogy | DoseWatch equivalent | Where it lives |
| --- | --- | --- |
| Shipping policy | Translator dictionary: rules saying which DICOM tag feeds which field | `Dictionaries/.../thesaurus.sql` |
| Warehouse rulebook | The Java code: which calculations use which fields, what gets logged | `dosewatch-all`, `dicom-listener` |
| Delivery receipts | The database: stored DICOM, processing states, results | the DoseWatch database |
| Courier scans | What the running code actually did | nothing recorded this before: the DWTrace agent does |

The three questions that fall out of this: which tags did DoseWatch use for this study, why is a result or value missing, and what happened to an object that never showed up.

## How DWTrace works

1. **Read the four sources.** Dictionary and source code are read from your checkout, the database read-only, and runtime events from small files the agent writes.
2. **Join them for one study.** For every tag in the stored DICOM it finds the translator rules that mention it, the field it maps to, the calculations that reference it, the database column it lands in, and the log statements that name it.
3. **Label every fact** with one of four labels (below). It never upgrades a rule to an event.
4. **Show gaps honestly.** No evidence is shown as *Unknown*, never as zero.
5. **Optionally add the runtime layer.** The agent records which tags were actually read and which ingestion decisions were made.

### The four labels

| Label | Meaning | Example |
| --- | --- | --- |
| Configured | A rule or the source code says it should be read | A translator rule maps tag (0020,0011) to a field |
| Stored | The value or state is in a database row or payload | The tag is in the stored DICOM file |
| Observed at runtime | The running code read it (agent) | The translator resolved it and found a value |
| Unknown | No evidence either way | The study was processed before the agent was attached |

The key sentence: **presence is not use.** A tag in a file may never be read; a rule may never run.

## What is new

Compare with what was available in the repositories I read. I did not survey every internal tool, so confirm with the team before presenting any item as a gap nobody covers.

| Question | Before (what you had to do) | With DWTrace | Label |
| --- | --- | --- | --- |
| Which tags does this study's translator read? | Find the translator in the SQL dictionary, resolve inheritance by hand | Whole-study tag trace joins every stored tag to its rules, including several rules per tag and control, reference and formula inputs | Configured + Stored |
| Which translator applies to this device? | Read `translator_configuration` and the device mapping tables | Candidate translators for the device, modality and data type; says *Unresolved* when several match, and flags a recorded translator that is not among them | Configured |
| Which tags were actually read? | Not recorded anywhere | The agent records the first read of each element per message: found or empty | Observed at runtime |
| Why is a value empty? | Compare rule, payload and code manually | Shows a tag that was read but absent from the payload | Configured + Observed |
| What happened to this object? | Look up return codes in the Java enum | Decodes the stored processing state into accepted, discarded (with reason) or unknown | Stored |
| What was refused or removed before storage? | A log line, or lost when duplicate rows are deleted | The agent records storage-limit refusals, dropped pixel data, filtered associations, duplicates removed, deferrals | Observed at runtime |
| Which log lines relate to this tag? | grep across about 1,200 files | Log index ties statements to the tags and fields they mention | Direct source dependency |

## The runtime agent, simply

- A small Java file attached with `-javaagent` when DoseWatch starts. It inserts recording calls into specific methods **when their classes load**. No DoseWatch source or build is changed.
- It writes small text files (JSON lines): which element, which tag path, found or empty, hashed study reference. **Never DICOM values.**
- Safety: off by default; nothing installed unless a flag is set; a failure inside it never changes a DoseWatch result or stops startup; writing is asynchronous and drops events rather than slowing DoseWatch.
- Setup: `GET /api/agent/setup` in DWTrace prints the exact option for each JVM.

## Glossary

- **Translator**: a set of rules turning one device's DICOM into DoseWatch fields.
- **Dictionary**: the SQL file holding all translators and rules.
- **Tag / path**: a DICOM attribute such as (0020,0011); a path may sit inside sequences or be an SR concept path.
- **Rule / element**: one line saying "read this tag into this field", optionally with a formula.
- **Outbox**: the dicom-listener's queue of received objects before they are processed.
- **Association**: one DICOM connection that may carry many objects.
- **Agent**: the `-javaagent` jar that records runtime events.
- **Evidence label**: Configured, Stored, Observed at runtime, Unknown.

## The Investigate tab (what an end user will use most)

Open **Investigate** in the sidebar. Five modes:

| Mode | What it does | Typical user |
| --- | --- | --- |
| Study | Ranked **findings** (what to look at first), tiles, a **why-is-this-missing** box, a filterable tag table, messages and ingestion decisions; exports and a shareable link | Support, developers |
| Tag impact | Which translators, calculations, columns and log lines a tag or field reaches, plus runtime reads | Developers, clinical applications |
| Compare | The differences between two studies: translators, tags, rules, runtime evidence, outcomes | Support |
| Setup check | Traffic-light check of dictionary, source, database, agent and events, with the exact fix for each gap and the `-javaagent` options | Anyone first running it |
| Demo | **Try the demo study** on the Study screen: synthetic, needs no database | Everyone, and for presentations |

Exports (Study mode): CSV, a Markdown note for a ticket, an HTML report in technical or customer mode (customer mode omits identifiers), and JSON. Attribute values are never included.

## A ten-minute demo, step by step

Needs the app running and a database connection (Database connection in the header). Without a database, use the HTML page instead.

1. Run `./run.ps1`. Open **Study flow**, pick a study.
2. **Stored DICOM tags → Trace whole study.** Point at the columns: rules (field and role), computations, declared storage, log statements, Runtime, Evidence.
3. Show a row that is *Configured and Stored* with *No read event recorded* or *Unknown* and say why that is the honest answer.
4. Show **Ingestion outcome** per message and the translator selection column (*Unresolved* with candidates).
5. Open `/api/agent/setup` to show how the agent is attached, and `/api/events/coverage` to show what has been collected.
6. If the agent was attached on a test system, show **Observed at runtime** counts and a tag that was read but absent.

No live system? In DWTrace press **Investigate → Try the demo study**; it is a synthetic study on a real translator. The HTML page has a similar walk-through in the section "Presence is not use".

## What you can say, and what you should not

**You can say**
- DWTrace joins the dictionary, the source code, the database and runtime events into one study view, and labels each fact.
- The runtime agent changes no DoseWatch code and records metadata only.
- The agent ran on the real translator class and recorded reads while leaving values unchanged; 91 DWTrace tests and 12 agent tests pass.
- DWTrace was run read-only against three real studies in a DoseWatch database. That run exposed three defects in DWTrace itself (an empty study reported as fine, rule matching missing when messages record no translator, slow payload fetching), all fixed with regression tests.
- Where there is no evidence, it says Unknown.

**Do not say**
- That DWTrace proves a tag was used in a historical study. Only studies processed while the agent was attached have runtime events.
- That it is validated in production or on a live DoseWatch server. It has not been run there yet.
- Any time or cost saving. None was measured; that is what the pilot is for.
- That it is the first, only or best tool of its kind. That is unsupported.
- That it covers every refusal. Refusals inside the external C-STORE library are not visible.

## Questions you may get

**Does it change DoseWatch?** No. The agent attaches at startup and instruments classes in memory. Nothing in the DoseWatch repositories was changed for it.

**Could it slow or break DoseWatch?** It is off unless enabled. When on, the inserted code is wrapped so a failure inside it is swallowed, writing is asynchronous and bounded, and a full queue drops events. The performance cost on a loaded system has not been measured; the pilot should measure it.

**Does it expose patient data?** It records no DICOM values. Study and object identifiers are salted hashes by default. DWTrace's own viewer can show stored values only when someone chooses to reveal identifiers.

**Is the runtime layer complete?** No. It records the first read of each element per message, not every read, and only from the moment it is attached. Earlier studies stay Unknown.

**Why trust the labels?** Because each label is tied to a source: a rule in the dictionary, a database row, or an event the agent wrote. Nothing is inferred by a model.

**What about the hooks for the SerphyLink consumer and the listener?** They were tested on stand-in classes with the real class names and method shapes, and the translator hook on the real class. They have not yet been seen running inside a real SerphyLink or listener process.

**What does the pilot need?** A test environment, an owner, ten real support questions.

## Numbers and where they come from

Measured 2026-10-30 from the local checkout. They are inventories, not usage.

| Figure | Source |
| --- | --- |
| 452 translators, 10,535 rules, 1,113 DICOM and SR paths | `thesaurus.sql` parsed by DWTrace (`GET /api/health`). Earlier README text says 455, 10,463, 1,119: the dictionary file has since changed |
| 2,092 device configurations | rows in `translator_configuration.sql` |
| 4,895 log statements (1,222 files) | DWTrace log index of `dosewatch-all` and `dicom-listener`, statements with a text message |
| 21 calculation families | DWTrace algorithm catalog on the current checkout (README text says 19 from an earlier snapshot) |
| 91 DWTrace tests, 12 agent tests | `pytest tests`, and `mvn verify` in `agent/` |

## Limits to keep in mind

- Configured is not used; only Observed shows use, and only while the agent is attached.
- The deck and the page were checked programmatically for layout, brand colours and fonts. The deck could not be rendered to images in this environment, so open it once in PowerPoint and flip through it before presenting.
- Brand font: the deck uses Calibri (an approved fallback). If your machines have Source Sans Pro, change the `FONT` constant in `build/build_deck.py` and rebuild.
- The logo is not included; add the approved GE HealthCare logo from Brand Central if the audience expects it.
- Examples marked "illustrative" in the page are patterns, not real study data. The two real examples come from a run on the real translator class with a synthetic file.
