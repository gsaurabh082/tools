import { test, before, after } from 'node:test';
import * as assert from 'node:assert/strict';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { Sandbox } from './Sandbox';
import { compareVersions, executeTool, flywayVersion } from './Tools';
import { appFrames, parseExceptions, parseStackTrace } from './StackTrace';
import { validateCitations } from '../analyzer/Citations';

let root: string;
let outside: string;
let sb: Sandbox;
const w = (rel: string, body: string) => {
  const p = path.join(root, rel);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, body);
};

before(() => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'srtest-'));
  root = path.join(base, 'ws');
  outside = path.join(base, 'outside.txt');
  fs.mkdirSync(root);
  fs.writeFileSync(outside, 'top secret');
  w('dosewatch-all/pom.xml', '<project><modules><module>core</module><module>web</module></modules></project>');
  w('dosewatch-all/core/src/StudyService.java', 'class StudyService {\n  void delete() {}\n  void audit() {}\n}\n');
  w('dosewatch-all/core/target/Hidden.java', 'class Hidden {}');
  w('dosewatch-all/.env', 'TOKEN=abc');
  w('dosewatch-all/db/V2__a.sql', 'CREATE TABLE study(id int);');
  w('dosewatch-all/db/V10__b.sql', 'ALTER TABLE study ADD x int;');
  w('dosewatch-all/db/V3__c.sql', 'CREATE TABLE other(id int);');
  sb = new Sandbox(root);
});
after(() => fs.rmSync(path.dirname(root), { recursive: true, force: true }));

test('sandbox blocks path escapes and secrets', () => {
  assert.throws(() => sb.resolve('../outside.txt'), /escapes/);
  assert.throws(() => sb.resolve(outside), /escapes/);
  assert.throws(() => sb.resolve('dosewatch-all/.env'), /denied/);
  assert.throws(() => sb.resolve('dosewatch-all/core/target/Hidden.java'), /excluded/);
});

test('read_file returns numbered lines and refuses secrets', async () => {
  const ctx = { sandbox: sb };
  const ok = await executeTool('read_file', { path: 'dosewatch-all/core/src/StudyService.java', start_line: 2, end_line: 3 }, ctx);
  assert.match(ok, /2:   void delete\(\)/);
  assert.match(await executeTool('read_file', { path: 'dosewatch-all/.env' }, ctx), /^ERROR/);
  assert.match(await executeTool('read_file', { path: '../outside.txt' }, ctx), /^ERROR/);
});

test('grep and find_usages skip target dirs', async () => {
  const ctx = { sandbox: sb };
  assert.match(await executeTool('grep', { pattern: 'class StudyService' }, ctx), /StudyService\.java:1:/);
  assert.equal(await executeTool('grep', { pattern: 'class Hidden' }, ctx), 'No matches');
  assert.match(await executeTool('find_usages', { symbol: 'audit' }, ctx), /StudyService\.java:3/);
  assert.match(await executeTool('grep', { pattern: '(' }, ctx), /invalid regex/);
});

test('flyway versions sort numerically', () => {
  const names = ['V10__b.sql', 'V2__a.sql', 'V3__c.sql', 'V2_1__x.sql'];
  names.sort((a, b) => compareVersions(flywayVersion(a), flywayVersion(b)));
  assert.deepEqual(names, ['V2__a.sql', 'V2_1__x.sql', 'V3__c.sql', 'V10__b.sql']);
});

test('read_migrations filters by table in version order', async () => {
  const out = await executeTool('read_migrations', { table: 'study' }, { sandbox: sb });
  assert.ok(out.indexOf('V2__a.sql') < out.indexOf('V10__b.sql'));
  assert.ok(!out.includes('V3__c.sql'));
});

test('list_repos reports maven modules', async () => {
  assert.match(await executeTool('list_repos', {}, { sandbox: sb }), /dosewatch-all \[maven\] modules: core, web/);
});

test('stack trace parsing', () => {
  const trace = `java.lang.IllegalStateException: boom
\tat com.gehc.dw.StudyService.delete(StudyService.java:42)
\tat org.springframework.aop.Foo.invoke(Foo.java:10)
Caused by: javax.persistence.PersistenceException: FK violation
\tat com.gehc.dw.StudyService$Inner.run(StudyService.java:77)`;
  const frames = parseStackTrace(trace);
  assert.equal(frames.length, 3);
  assert.deepEqual(appFrames(frames).map((f) => f.simpleClass), ['StudyService', 'StudyService']);
  assert.deepEqual(parseExceptions(trace).map((e) => e.type), ['java.lang.IllegalStateException', 'javax.persistence.PersistenceException']);
});

test('citation validation flags missing files and out-of-range lines', () => {
  const md = 'See dosewatch-all/core/src/StudyService.java:2 and dosewatch-all/core/src/StudyService.java:99 and nope/Missing.java:1';
  const c = validateCitations(md, sb);
  assert.equal(c.total, 3);
  assert.equal(c.verified, 1);
  assert.equal(c.invalid.length, 2);
});
