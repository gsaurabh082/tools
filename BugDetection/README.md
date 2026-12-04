# BugDetection

- `sr-assistant/` - the tool (launched from DevHub as **SR Assistant**): ticket in, likely root cause and fix out,
  with file:line evidence from the DoseWatch code. Quick triage (~2 min) or full analysis.
  Works from a Jira key, or offline from a Jira **XML export** (Import a Jira XML export on the Investigate screen).
- `SR-6822.xml` - a sample Jira XML export (also used by the importer's test).
- `dosewatch_sr_to_fix_prompt.md` - the original prompt the assistant's system prompt was built from
  (the live one is `sr-assistant/prompts/sr-analysis-system.md`).

Run without DevHub: `sr-assistant/start.bat` (opens windows) or `sr-assistant/start-hidden.ps1` (headless).
