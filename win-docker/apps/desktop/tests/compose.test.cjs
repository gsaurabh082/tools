const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const loaded = { exports: {} };
const source = fs.readFileSync(path.join(__dirname, "../src/renderer/compose.ts"), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
new Function("module", "exports", compiled)(loaded, loaded.exports);
const { summarizeCompose, retainComposeFailure, boundedLog, LOG_LIMIT, composeRemedy, projectName } = loaded.exports;
const row = (service, state = "running", Health = "") => ({ Service: service, Name: service + "-1", State: state, Health });

test("JSON arrays and NDJSON report the same services", () => {
  const rows = [row("web"), row("db")];
  assert.equal(summarizeCompose(JSON.stringify(rows)).services, 2);
  assert.equal(summarizeCompose(rows.map(JSON.stringify).join("\n")).state, "running");
});
test("partially running and unhealthy projects never appear fully running", () => {
  assert.equal(summarizeCompose(JSON.stringify([row("web"), row("db", "exited")])).state, "partial");
  assert.equal(summarizeCompose(JSON.stringify([row("db", "running", "unhealthy")])).state, "partial");
  assert.equal(summarizeCompose(JSON.stringify([row("db", "restarting")])).state, "partial");
});
test("replicas count once per service and ports remain inspectable", () => {
  const rows = [row("web"), { ...row("web"), Name: "web-2", Publishers: [{ PublishedPort: 8080, TargetPort: 80, Protocol: "tcp" }] }];
  const status = summarizeCompose(JSON.stringify(rows));
  assert.equal(status.services, 1); assert.equal(status.rows.length, 2);
  assert.match(status.rows[1].ports, /8080.*80\/tcp/);
});
test("missing or malformed status cannot be mistaken for zero services", () => {
  assert.throws(() => summarizeCompose("WARNING: invalid output"));
  assert.throws(() => summarizeCompose('[{"Service":"web"}]'));
  assert.equal(summarizeCompose("[]").state, "empty");
  assert.equal(summarizeCompose(" ").services, 0);
});
test("operation failures preserve the prior count and timestamp", () => {
  const previous = summarizeCompose(JSON.stringify([row("web")]));
  const failed = retainComposeFailure(previous, "Failed", "port unavailable");
  assert.equal(failed.services, 1); assert.equal(failed.updatedAt, previous.updatedAt);
  assert.equal(failed.rows[0].state, "running"); assert.equal(failed.stale, true);
  assert.equal(retainComposeFailure(undefined, "Failed", "details").services, undefined);
});
test("log bounds retain the newest error", () => {
  const text = boundedLog("x".repeat(LOG_LIMIT * 2), "newest failure");
  assert.ok(text.length < LOG_LIMIT + 100); assert.ok(text.endsWith("newest failure"));
  assert.match(text, /truncated/);
});
test("error remedies distinguish authentication, conflicts, and files", () => {
  assert.equal(composeRemedy("unauthorized"), "registry");
  assert.equal(composeRemedy("address already in use"), "conflict");
  assert.equal(composeRemedy("could not parse YAML"), "folder");
  assert.equal(composeRemedy("engine offline"), "retry");
});
test("recent projects identify their parent folders on Windows and Linux", () => {
  assert.equal(projectName("C:\\work\\payments\\compose.yaml"), "payments · compose.yaml");
  assert.equal(projectName("/work/catalog/docker-compose.yml"), "catalog · docker-compose.yml");
});
