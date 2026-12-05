#!/usr/bin/env node
'use strict';

// Build the self-contained desktop backend:
//   1. build the React app into frontend/dist
//   2. freeze backend/iomt_desktop.py with PyInstaller into backend/dist/iomt-backend
//   3. start the frozen binary and check /api/health and /
//
// The binary is then picked up by electron-builder (desktop/electron-builder.yml).

import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const desktopDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const repositoryRoot = path.resolve(desktopDir, '..');
const backendDir = path.join(repositoryRoot, 'backend');
const frontendDir = path.join(repositoryRoot, 'frontend');
const specPath = path.join(backendDir, 'iomt-backend.spec');
const viteBin = path.join(frontendDir, 'node_modules', 'vite', 'bin', 'vite.js');
const binaryPath = path.join(
  backendDir,
  'dist',
  'iomt-backend',
  process.platform === 'win32' ? 'iomt-backend.exe' : 'iomt-backend',
);

function pythonForBuild() {
  const executable = process.platform === 'win32' ? 'python.exe' : 'python';
  const pythonDirectory = process.platform === 'win32' ? 'Scripts' : 'bin';
  const candidates = [
    process.env.IOMT_PYTHON,
    path.join(backendDir, '.venv', pythonDirectory, executable),
    path.join(repositoryRoot, '.venv', pythonDirectory, executable),
  ].filter(Boolean);

  return (
    candidates.find((candidate) => fs.existsSync(candidate)) ||
    (process.platform === 'win32' ? 'python' : 'python3')
  );
}

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { stdio: 'inherit', ...options });
  if (result.error) throw new Error(`Could not run ${command}: ${result.error.message}`);
  if (result.status !== 0) {
    throw new Error(`${command} ${args.join(' ')} exited with code ${result.status}.`);
  }
}

function findFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once('error', reject);
    server.listen({ host: '127.0.0.1', port: 0 }, () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

function httpStatus(url) {
  return new Promise((resolve) => {
    const request = http.get(url, { timeout: 1000 }, (response) => {
      response.resume();
      resolve(response.statusCode);
    });
    request.once('timeout', () => {
      request.destroy();
      resolve(0);
    });
    request.once('error', () => resolve(0));
  });
}

function delay(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

async function smokeCheck() {
  const port = await findFreePort();
  const child = spawn(
    binaryPath,
    ['--port', String(port), '--frontend-dir', path.join(frontendDir, 'dist'), '--watch-stdin'],
    { stdio: ['pipe', 'inherit', 'inherit'] },
  );

  try {
    const deadline = Date.now() + 30000;
    let health = 0;

    while (Date.now() < deadline) {
      if (child.exitCode !== null) {
        throw new Error(`The frozen backend exited with code ${child.exitCode}.`);
      }
      health = await httpStatus(`http://127.0.0.1:${port}/api/health`);
      if (health === 200) break;
      await delay(100);
    }

    if (health !== 200) throw new Error('The frozen backend did not answer /api/health.');

    const root = await httpStatus(`http://127.0.0.1:${port}/`);
    if (root !== 200) throw new Error(`The frozen backend served / with HTTP ${root}.`);

    console.log('[sidecar] smoke check ok: /api/health 200, / 200');
  } finally {
    try {
      child.stdin.end();
    } catch {
      // already gone
    }
    if (child.exitCode === null) child.kill('SIGTERM');
  }
}

async function main() {
  const python = pythonForBuild();

  const pyinstaller = spawnSync(python, ['-m', 'PyInstaller', '--version'], {
    encoding: 'utf8',
  });
  if (pyinstaller.status !== 0) {
    throw new Error(
      `PyInstaller is not installed for ${python}. Install the build requirements with:\n` +
        `  ${python} -m pip install -r backend/requirements-build.txt`,
    );
  }
  console.log(`[sidecar] PyInstaller ${pyinstaller.stdout.trim()}`);

  console.log('[sidecar] building the frontend');
  if (!fs.existsSync(viteBin)) {
    throw new Error(`Vite is not installed in ${frontendDir}. Run "npm ci" in frontend/ first.`);
  }
  // Run Vite's JS entrypoint rather than `npm run build`: Node refuses to spawn the
  // npm.cmd shim on Windows without a shell (EINVAL since CVE-2024-27980).
  run(process.execPath, [viteBin, 'build'], { cwd: frontendDir });

  console.log('[sidecar] freezing the backend with PyInstaller (this takes a minute)');
  run(
    python,
    [
      '-m',
      'PyInstaller',
      '--noconfirm',
      '--clean',
      '--distpath',
      path.join(backendDir, 'dist'),
      '--workpath',
      path.join(backendDir, 'build'),
      specPath,
    ],
    { cwd: backendDir },
  );

  if (!fs.existsSync(binaryPath)) {
    throw new Error(`PyInstaller finished without producing ${binaryPath}.`);
  }

  await smokeCheck();
  console.log(`[sidecar] ready: ${binaryPath}`);
}

main().catch((error) => {
  console.error(`[sidecar] ${error.message}`);
  process.exit(1);
});
