import { test } from 'node:test';
import * as assert from 'node:assert/strict';
import * as fs from 'fs';
import * as path from 'path';
import { htmlToText, parseJiraXml } from './JiraXmlImport';
import { issueToSR } from './JiraMapper';

const SAMPLE = path.join(__dirname, '../../../../../SR-6822.xml');

test('htmlToText decodes Jira escaped html', () => {
  assert.equal(htmlToText('&lt;p&gt;Hello &lt;b&gt;you&lt;/b&gt;&amp;co&lt;br/&gt;next&lt;/p&gt;'), 'Hello you&co\nnext');
});

test('rejects files that are not a Jira issue export', () => {
  assert.throws(() => parseJiraXml('<html></html>'), /Jira XML/);
});

test('parses a real SR export (SR-6822.xml in BugDetection)', { skip: !fs.existsSync(SAMPLE) }, () => {
  const issue = parseJiraXml(fs.readFileSync(SAMPLE, 'utf-8'));
  assert.equal(issue.key, 'SR-6822');
  assert.ok(issue.summary.length > 5);
  assert.ok(issue.comments.length >= 5, 'comments parsed');
  assert.ok(!/&lt;|<p>/.test(issue.comments[0].body), 'comment html stripped');
  assert.ok(issue.attachments.some((a) => /xlsx/.test(a)));
  assert.ok(Object.keys(issue.namedCustomFields).length > 3);
  const sr = issueToSR(issue);
  assert.equal(sr.jiraKey, 'SR-6822');
  assert.match(sr.additionalContext ?? '', /Recent comments/);
});
