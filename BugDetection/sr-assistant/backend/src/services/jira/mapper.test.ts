import { test } from 'node:test';
import * as assert from 'node:assert/strict';
import { parseDescriptionSections } from './JiraMapper';

test('splits wiki/markdown headed descriptions into SR fields', () => {
  const s = parseDescriptionSections(
    'Intro\nh3. Steps to reproduce\n1. Open study\n2. Click DOSE\n*Expected result:* tab shows\n*Actual result:* tab missing\nImpact: clinicians blocked\nh3. Notes\nignore me',
  );
  assert.equal(s.stepsToReproduce, '1. Open study\n2. Click DOSE');
  assert.equal(s.expectedBehavior, 'tab shows');
  assert.equal(s.actualBehavior, 'tab missing');
  assert.equal(s.customerImpact, 'clinicians blocked');
});

test('plain text without headings yields nothing', () => {
  assert.deepEqual(parseDescriptionSections('plain text. Result: fine'), {});
});
