import test from 'node:test';
import assert from 'node:assert/strict';
import {
  cleanName,
  parseDeviceNames,
  withDeviceName,
  MAX_NAME_LENGTH,
} from '../src/lib/deviceNames.js';

test('cleanName trims, collapses spaces and limits length', () => {
  assert.equal(cleanName('  Virtual   Hub  '), 'Virtual Hub');
  assert.equal(cleanName('x'.repeat(100)).length, MAX_NAME_LENGTH);
  assert.equal(cleanName(null), '');
});

test('parseDeviceNames ignores corrupt or wrongly shaped storage', () => {
  assert.deepEqual(parseDeviceNames('not json'), {});
  assert.deepEqual(parseDeviceNames('[1,2]'), {});
  assert.deepEqual(parseDeviceNames('{"192.168.0.3":" Hub ","192.168.0.4":""}'), {
    '192.168.0.3': 'Hub',
  });
});

test('withDeviceName sets a name and an empty name resets it', () => {
  const named = withDeviceName({}, '192.168.0.3', 'Hub');
  assert.deepEqual(named, { '192.168.0.3': 'Hub' });
  assert.deepEqual(withDeviceName(named, '192.168.0.3', '  '), {});
});
