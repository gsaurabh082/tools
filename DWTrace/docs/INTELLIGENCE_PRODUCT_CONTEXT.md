# DoseWatch Intelligence Platform product context

Recorded: 2026-10-01

This document preserves the user's expanded product vision before further implementation. DoseWatch Intelligence Center is the proposed intelligence workspace, DoseWatch Intelligence Copilot is its conversational experience, and DWTrace provides the evidence foundation. The broader direction is a DoseWatch Intelligence Platform using historical data, LLM explanations, predictive analytics and governed clinical decision support.

The existing Intelligence Center page is a design prototype with synthetic examples. Recording this context does not implement predictive models, establish production data coverage, validate clinical claims or authorize automated care decisions.

## Product questions

The platform should progressively answer:

- What happened, with source and runtime evidence?
- What is likely to happen next, over a defined horizon?
- What should the responsible team review or investigate?
- Which patients warrant exposure review under approved local policies?
- Which sites may experience operational or support issues next month?

## Seven layers of the product vision

| Layer | Intended capabilities | Evidence and data needed |
| --- | --- | --- |
| 1 Explainability | Study ingestion trace, DICOM tag lineage, database lineage, algorithm lineage, service and UI lineage, audit trail | Actual study selection, translator rules, persisted facts, calculation versions and recorded runtime events |
| 2 Predictive intelligence | Patient exposure forecasting, threshold review signals, high-priority patient identification, repeat-imaging prediction | Approved patient linkage, history completeness, named dose quantities, planned exams or validated frequency models, indication/context and validated target labels |
| 3 Operational prediction | Scanner dose drift, protocol or calibration investigation signals, maintenance planning, site trend forecasting | Comparable protocol and patient-size cohorts, baseline windows, QC/service records and observed operational telemetry |
| 4 Quality prediction | Protocol outliers, missing-input patterns, exam/ingestion failure prediction | Versioned local protocol rules, study/series features, exact missing tags and paths, historical observed outcomes |
| 5 Knowledge copilot | Explain missing results, reconstruct root-cause evidence, retrieve similar cases, guide investigation | Approved read-only tools, evidence retrieval, configuration history and actual failure context |
| 6 Product intelligence | Business-critical tag ranking, feature dependencies on Study Instance UID, translator change impact | Source/configuration dependency graph, deployed versions, affected algorithms, services, UI screens, worklists and customer scopes |
| 7 Customer success intelligence | Support-demand signals, ticket risk, configuration risk, workflow bottlenecks and escalation outlook | DoseWatch operational history plus permissioned ticket/escalation labels, deployment/configuration and meaningful adoption telemetry |

Clinical decision support is an intended future capability requiring an agreed intended use, qualified review and applicable validation. The copilot presents evidence and review suggestions; it does not independently choose imaging or treatment.

## User supplied scenarios to preserve

All values, probabilities, table names and root causes in this section are illustrative product scenarios. They must not appear as verified customer findings.

### Explain an SSDE result

The user proposes explaining an SSDE value of 14.2 through CTDIvol (0018,9345), Pixel Spacing (0028,0030), water-equivalent diameter, a database destination such as `DW_STUDY_METRICS.SSDE`, and a patient dose summary screen.

Implementation must resolve the actual formula, all prerequisites, reference factors, units, destination and UI dependency from the relevant source/version and runtime evidence. The example tag list is not a complete SSDE or water-equivalent calculation contract, and the named table is not confirmed schema.

### Patient exposure and review forecasting

The proposed narrative uses historical values of 45 mGy in 2025 and 62 mGy in 2026 year to date, a pattern of four chest and two abdomen CT exams annually, and a projected annual value of 110 mGy with an 85% threshold-exceedance probability. A second leadership example uses 118 mGy and 83%, driven by four future appointments, an oncology pathway and higher protocol dose.

Preserve the desired interaction: history → future exam assumptions → forecast → explanation → qualified review. Before using these numbers, define a compatible quantity, organ/anatomy and calculation method. Do not sum CTDIvol values into a patient absorbed-dose total, mix dose quantities or invent a calibrated probability. Protocol or alternate-modality suggestions require clinician/physicist review of the indication and diagnostic benefit.

### Repeat imaging and priority review

The proposed repeat-imaging scenario forecasts another CT within 14 days using a similar oncology pathway in 92% of matching patients. Another scenario flags a possible local-policy threshold exceedance within 90 days.

These are proposed prediction targets. A predicted repeat exam does not establish that imaging is unnecessary. Required evidence includes cohort definition, clinical pathway context, scheduling coverage, sample size, censoring and validation.

### Scanner and site trends

The scanner scenario starts from average CTDIvol 10.2 and predicts a 15% rise relative to the site baseline within 30 days. The site scenario proposes a monthly value of 8,500 mGy and a projected 9,800 mGy next quarter.

Implement scanner comparisons with matched protocols, anatomy and patient-size cohorts. A drift signal prompts investigation; calibration concerns need QC evidence. Replace an undefined site dose total with an explicit compatible event/cohort metric and denominator. Monthly and quarterly periods must be aligned before comparison.

### Quality and failure signals

The proposed chest protocol example compares an expected 6–8 mGy with an observed 17 mGy. Another example gives a 72% DICOM rejection likelihood based on missing tags similar to prior rejected studies.

Protocol ranges must identify the dose indicator, patient/cohort context and locally approved rule. Failure likelihood requires real labelled outcomes and calibration; similarity alone does not justify the percentage.

### Knowledge copilot root cause

The proposed missing-organ-dose explanation identifies study 123456, missing contour information, tag (3006,0039), fourteen similar historical cases and a disabled contour export on the modality.

Treat this as an investigation scenario. Confirm that the applicable algorithm expects this contour representation, inspect its actual inputs and ingestion evidence, and verify the configuration before asserting a cause. The example tag is not a universal organ-dose prerequisite. Similar-case counts and remediation must come from scoped evidence.

### Engineering and customer success questions

Preserve these prepared questions:

- Which DICOM tags are most business critical, and what ranking definition supports the answer?
- Which features depend on Study Instance UID?
- If translator X changes, which customer workflows may be affected?
- Which sites have rising missing-study, ingestion-failure and protocol-variance signals?
- Which sites have elevated support-ticket risk in the next 30 days, where a validated model and labels are available?

Change-impact answers distinguish configured dependencies from observed use and confirmed breakage. Customer-success answers distinguish operational review signals from validated ticket probabilities.

## Leadership narrative

Proposed positioning: **Predictive Radiation Safety & Operational Intelligence**.

Using DoseWatch historical data, ingestion patterns, protocol behavior and clinical workflows, the platform can aim to explain dose events, forecast defined exposure or operational targets, and guide evidence-backed investigation before issues escalate.

The leadership demo should connect evidence to an accountable action: a defined review signal, forecast horizon, supported drivers, uncertainty, evidence links and a qualified owner. DWTrace remains valuable because it makes each prediction and explanation inspectable.

Potential outcomes to evaluate include improved exposure-review workflows, reduced avoidable support effort, faster issue investigation, better data quality, compliance-supporting audit evidence and stronger customer adoption. These are pilot hypotheses, not demonstrated outcomes. Regulatory readiness and patient benefit must be assessed against the actual intended use and deployment.

## Context for the next implementation discussion

1. Retain dedicated feature tabs and separate the Intelligence Center workspace from DWTrace investigation.
2. Agree the first narrow target, site/modality scope and audience before choosing a predictive model.
3. Discover actual database schema and historical coverage; map source, runtime and external evidence explicitly.
4. Define quantity, units, denominator, horizon, exclusions, coverage gate and evidence status for every score or forecast.
5. Build rules and historical ledgers first; add predictive models only with suitable labels and validation.
6. Compute through approved analytical tools. Use local LLM/MCP integration for scoped retrieval and explanations, not invented calculations or arbitrary SQL.
7. Show missing/unknown evidence, model applicability and calibrated uncertainty alongside results.
8. Keep patient and configuration decisions under authorized human review.
9. Evaluate measured pilot outcomes and release gates before making leadership claims.

This context supplements the existing requirements and roadmap. It does not replace the original ingestion, tag-consumption, translator, algorithm, storage and worklist tracing requirements.
