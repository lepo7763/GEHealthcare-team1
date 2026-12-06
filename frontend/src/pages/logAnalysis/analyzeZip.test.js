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
