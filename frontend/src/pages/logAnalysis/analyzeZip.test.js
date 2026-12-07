import assert from 'node:assert/strict';
import test from 'node:test';

import { packageFiles } from './analyzeZip.js';

test('packageFiles keeps paths from folders dropped onto the workspace', () => {
  const file = {
    name: 'container.log',
    relativePath: 'diagnostic-package/logs/iomt/api/container.log',
    size: 12,
  };

  assert.deepEqual(
    packageFiles([file]).map(({ path }) => path),
    ['logs/iomt/api/container.log'],
  );
});

test('packageFiles includes Netshoot capture archives from an extracted package', () => {
  const file = {
    name: 'job-artifacts.zip',
    relativePath: 'diagnostic-package/netshoot/node-a/job-artifacts.zip',
    size: 12,
  };

  assert.deepEqual(
    packageFiles([file]).map(({ path }) => path),
    ['netshoot/node-a/job-artifacts.zip'],
  );
});
