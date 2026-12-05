'use strict';

// Starts and supervises the Python backend as a child process.
//
// Development: runs the backend source with the repository's virtualenv.
// Packaged: runs the PyInstaller binary shipped in resources/backend.
//
// The child's stdin is a pipe. When this process dies — even a hard kill — the pipe
// closes, the backend's --watch-stdin watchdog sees EOF and exits, so no backend is
// ever orphaned holding a port or a half-finished collection.
//
// TODO: rotate backend.log; it currently grows for the life of the installation.

const { app } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const path = require('node:path');

const HEALTH_INTERVAL_MS = 100;
const HEALTH_TIMEOUT_MS = 30000;
const MAX_ATTEMPTS = 3;
const KILL_GRACE_MS = 3000;

let currentChild = null;

function backendLogPath() {
  return path.join(app.getPath('userData'), 'backend.log');
}

function appendLog(text) {
  try {
    fs.appendFileSync(backendLogPath(), text);
  } catch {
    // A read-only user-data directory must not take the app down; keep the lines on
    // the terminal where they are still useful.
    process.stdout.write(text);
  }
}

function firstExisting(paths) {
  return paths.find((candidate) => candidate && fs.existsSync(candidate));
}

function venvPython(directory) {
  return path.join(
    directory,
    '.venv',
    process.platform === 'win32' ? 'Scripts' : 'bin',
    process.platform === 'win32' ? 'python.exe' : 'python',
  );
}

// Where the backend binary lives and which frontend build it should serve.
function backendCommand() {
  const repositoryRoot = path.resolve(__dirname, '..', '..');
  const overrideBinary = process.env.IOMT_BACKEND_BIN;

  if (overrideBinary) {
    return {
      command: overrideBinary,
      args: [],
      cwd: path.dirname(overrideBinary),
      frontendDir:
        process.env.IOMT_FRONTEND_DIR || path.join(repositoryRoot, 'frontend', 'dist'),
    };
  }

  if (app.isPackaged) {
    const executable = process.platform === 'win32' ? 'iomt-backend.exe' : 'iomt-backend';
    const command = path.join(process.resourcesPath, 'backend', executable);
    if (!fs.existsSync(command)) {
      throw new Error(`The bundled backend is missing from ${command}. Reinstall the app.`);
    }
    return {
      command,
      args: [],
      cwd: path.dirname(command),
      frontendDir:
        process.env.IOMT_FRONTEND_DIR || path.join(process.resourcesPath, 'frontend'),
    };
  }

  const backendDir = path.join(repositoryRoot, 'backend');
  const command =
    process.env.IOMT_PYTHON ||
    firstExisting([venvPython(backendDir), venvPython(repositoryRoot)]) ||
    (process.platform === 'win32' ? 'python' : 'python3');

  return {
    command,
    args: ['-m', 'iomt_desktop'],
    cwd: backendDir,
    frontendDir:
      process.env.IOMT_FRONTEND_DIR || path.join(repositoryRoot, 'frontend', 'dist'),
  };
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

function isHealthy(port) {
  return new Promise((resolve) => {
    const request = http.get(
      { host: '127.0.0.1', port, path: '/api/health', timeout: 1000 },
      (response) => {
        response.resume();
        resolve(response.statusCode === 200);
      },
    );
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

async function waitForHealth(child, port) {
  const deadline = Date.now() + HEALTH_TIMEOUT_MS;

  while (Date.now() < deadline) {
    // A missing pid means spawn itself failed; a set exitCode means it already died.
    if (child.pid === undefined || child.exitCode !== null) return false;
    if (await isHealthy(port)) return true;
    await delay(HEALTH_INTERVAL_MS);
  }

  return false;
}

function stopChild(child) {
  if (!child || child.exitCode !== null) return;

  try {
    // Closing stdin is also what the --watch-stdin watchdog reacts to.
    child.stdin.end();
  } catch {
    // already gone
  }
  try {
    child.kill('SIGTERM');
  } catch {
    // already gone
  }

  const forceKill = setTimeout(() => {
    try {
      if (child.exitCode === null) child.kill('SIGKILL');
    } catch {
      // already gone
    }
  }, KILL_GRACE_MS);
  forceKill.unref();
}

// Start the backend on a free loopback port and resolve once /api/health answers.
async function startBackend() {
  const spec = backendCommand();
  const logPath = backendLogPath();

  try {
    fs.mkdirSync(app.getPath('userData'), { recursive: true });
  } catch {
    // appendLog falls back to stdout when the directory cannot be created.
  }

  if (!fs.existsSync(path.join(spec.frontendDir, 'index.html'))) {
    throw new Error(
      `The built frontend is missing at ${spec.frontendDir}. ` +
        'Run "npm run build" in frontend/ first.',
    );
  }

  let lastFailure = 'The backend did not start.';

  for (let attempt = 1; attempt <= MAX_ATTEMPTS; attempt += 1) {
    const port = await findFreePort();
    const args = [
      ...spec.args,
      '--port',
      String(port),
      '--frontend-dir',
      spec.frontendDir,
      '--watch-stdin',
    ];

    appendLog(
      `\n=== ${new Date().toISOString()} attempt ${attempt}: ` +
        `${spec.command} ${args.join(' ')} ===\n`,
    );

    const child = spawn(spec.command, args, {
      cwd: spec.cwd,
      env: {
        ...process.env,
        // Resolved packages and logs belong with the app's own data. The backend reads
        // KUBECONFIG from the environment too, when the user has one.
        IOMT_WORK_DIR: path.join(app.getPath('userData'), 'packages'),
        PYTHONUNBUFFERED: '1',
      },
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });

    let spawnFailure = null;
    currentChild = child;
    child.stdout.on('data', appendLog);
    child.stderr.on('data', appendLog);
    child.once('error', (error) => {
      spawnFailure = error;
      appendLog(`\nbackend spawn error: ${error.message}\n`);
    });
    child.once('exit', (code, signal) =>
      appendLog(`\nbackend exited (code ${code}, signal ${signal})\n`),
    );

    if (await waitForHealth(child, port)) {
      return { port, url: `http://127.0.0.1:${port}/`, logPath };
    }

    lastFailure = spawnFailure
      ? `The backend could not be started: ${spawnFailure.message}`
      : child.exitCode !== null
        ? `The backend exited with code ${child.exitCode}.`
        : `The backend did not answer /api/health on port ${port}.`;
    stopChild(child);
  }

  throw new Error(`${lastFailure} See ${logPath} for details.`);
}

function stopBackend() {
  stopChild(currentChild);
  currentChild = null;
}

module.exports = {
  backendLogPath,
  startBackend,
  stopBackend,
};
