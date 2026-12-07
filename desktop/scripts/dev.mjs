#!/usr/bin/env node
'use strict';

// One command for desktop development: start the backend on a free port, start Vite
// with its /api proxy pointed at that port, then open Electron on the Vite URL.
// Browser development (uvicorn + `npm run dev` in frontend/) is unchanged.

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import { createRequire } from 'node:module';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);

const desktopDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const repositoryRoot = path.resolve(desktopDir, '..');
const backendDir = path.join(repositoryRoot, 'backend');
const frontendDir = path.join(repositoryRoot, 'frontend');
const viteBin = path.join(frontendDir, 'node_modules', 'vite', 'bin', 'vite.js');

const READY_TIMEOUT_MS = 30000;
const children = [];
let shuttingDown = false;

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

function ping(url) {
  return new Promise((resolve) => {
    const request = http.get(url, { timeout: 1000 }, (response) => {
      response.resume();
      resolve(true);
    });
    request.once('timeout', () => {
      request.destroy();
      resolve(false);
    });
    request.once('error', () => resolve(false));
  });
}

function delay(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

async function waitFor(url, child) {
  const deadline = Date.now() + READY_TIMEOUT_MS;

  while (Date.now() < deadline) {
    if (child.pid === undefined || child.exitCode !== null) return false;
    if (await ping(url)) return true;
    await delay(100);
  }

  return false;
}

function pythonForDevelopment() {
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

function stopChild(child) {
  if (!child || child.exitCode !== null) return;

  try {
    // The backend also exits on stdin EOF, which is this pipe.
    child.stdin.end();
  } catch {
    // already gone
  }
  try {
    child.kill('SIGTERM');
  } catch {
    // already gone
  }
}

function shutdown(code) {
  if (shuttingDown) return;
  shuttingDown = true;

  for (const child of children) stopChild(child);

  // Give uvicorn and Vite a moment to release their ports, then stop for sure.
  setTimeout(() => process.exit(code), 1500);
}

async function main() {
  if (!fs.existsSync(viteBin)) {
    console.error(`[desktop] Vite is not installed in ${frontendDir}. Run "npm ci" in frontend/ first.`);
    process.exit(1);
  }

  const backendPort = await findFreePort();
  const python = pythonForDevelopment();
  const backend = spawn(
    python,
    ['-m', 'iomt_desktop', '--port', String(backendPort), '--watch-stdin'],
    {
      cwd: backendDir,
      env: { ...process.env, PYTHONUNBUFFERED: '1' },
      stdio: ['pipe', 'inherit', 'inherit'],
    },
  );
  children.push(backend);
  backend.on('error', (error) => {
    console.error(`[desktop] could not start the backend: ${error.message}`);
    shutdown(1);
  });
  backend.on('exit', (code) => {
    if (shuttingDown) return;
    console.error(`[desktop] the backend exited (code ${code}).`);
    shutdown(code ?? 1);
  });
  console.log(`[desktop] backend: http://127.0.0.1:${backendPort}`);

  const vitePort = await findFreePort();
  const vite = spawn(
    process.execPath,
    [viteBin, '--host', '127.0.0.1', '--port', String(vitePort), '--strictPort'],
    {
      cwd: frontendDir,
      env: { ...process.env, VITE_API_TARGET: `http://127.0.0.1:${backendPort}` },
      stdio: 'inherit',
    },
  );
  children.push(vite);
  vite.on('error', (error) => {
    console.error(`[desktop] could not start Vite: ${error.message}`);
    shutdown(1);
  });
  vite.on('exit', (code) => {
    if (shuttingDown) return;
    console.error(`[desktop] Vite exited (code ${code}).`);
    shutdown(code ?? 1);
  });
  console.log(`[desktop] vite:    http://127.0.0.1:${vitePort}`);

  const [backendReady, viteReady] = await Promise.all([
    waitFor(`http://127.0.0.1:${backendPort}/api/health`, backend),
    waitFor(`http://127.0.0.1:${vitePort}/`, vite),
  ]);

  if (!backendReady || !viteReady) {
    console.error(`[desktop] the ${backendReady ? 'Vite server' : 'backend'} did not start in time.`);
    shutdown(1);
    return;
  }

  const electron = spawn(require('electron'), ['.', ...process.argv.slice(2)], {
    cwd: desktopDir,
    env: { ...process.env, IOMT_APP_URL: `http://127.0.0.1:${vitePort}/` },
    stdio: 'inherit',
  });
  children.push(electron);
  electron.on('error', (error) => {
    console.error(`[desktop] could not start Electron: ${error.message}`);
    shutdown(1);
  });
  electron.on('exit', (code) => shutdown(code ?? 0));

  console.log('[desktop] Electron running. Close the window or press Ctrl+C to stop everything.');
}

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => shutdown(0));
}

process.on('uncaughtException', (error) => {
  console.error(error);
  shutdown(1);
});

main().catch((error) => {
  console.error(error);
  shutdown(1);
});
