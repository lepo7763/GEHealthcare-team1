import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  DEFAULT_SETTINGS,
  getSettings,
  parseSettings,
  saveSettings,
  validateSettings,
} from './settings.js';

test('defaults are valid', () => {
  assert.deepEqual(validateSettings(DEFAULT_SETTINGS), {});
});

test('missing or corrupt storage gives the defaults', () => {
  for (const text of [null, '', 'not json', 'null', '[]']) {
    assert.deepEqual(parseSettings(text), DEFAULT_SETTINGS);
  }
});

test('bad stored values fall back one by one', () => {
  const parsed = parseSettings(
    JSON.stringify({ lockMinutes: 0, umfDuration: '5', promSince: 'custom', netshootDuration: '45' }),
  );
  assert.equal(parsed.lockMinutes, 5);
  assert.equal(parsed.umfDuration, '60');
  assert.equal(parsed.promSince, '24');
  assert.equal(parsed.netshootDuration, '45');
});

test('invalid input is reported per field', () => {
  const errors = validateSettings({
    ...DEFAULT_SETTINGS,
    host: 'two words',
    netshootDuration: '601',
    umfDuration: '1.5',
  });
  assert.deepEqual(Object.keys(errors).sort(), ['host', 'netshootDuration', 'umfDuration']);
});

test('saving without browser storage still applies for this session', () => {
  assert.equal(saveSettings({ ...DEFAULT_SETTINGS, lockMinutes: 10, host: ' lab-host ' }), false);
  assert.equal(getSettings().lockMinutes, 10);
  assert.equal(getSettings().host, 'lab-host');
});
