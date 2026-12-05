'use strict';

// Thin Electron shell around the IoMT Analysis Tool web app.
//
// The UI and the API are served from one origin (Vite in development, the bundled
// backend in production), so the renderer is an ordinary web page: no preload, no IPC,
// no Node integration. This file only owns the window and app lifecycle.
//
// IOMT_APP_URL overrides what the window loads. Without it, this file starts the
// backend and loads that address. TODO: a dev script that points it at the Vite server.

const path = require('node:path');

const { app, BrowserWindow, dialog } = require('electron');

const { backendLogPath, startBackend, stopBackend } = require('./backend');

const APP_TITLE = 'IoMT Analysis Tool';
const APP_URL = process.env.IOMT_APP_URL;

let mainWindow = null;

app.setName(APP_TITLE);

// Electron does not always adopt the name for userData in development (it can fall back
// to "chromium", which would share localStorage and logs with other Electron dev apps).
// Resolved after `ready`: the appData path is not reliably available while loading.
function configureUserDataPath() {
  try {
    app.setPath('userData', path.join(app.getPath('appData'), APP_TITLE));
  } catch (error) {
    // Keep Electron's default directory rather than failing to start over a log path.
    console.warn(`Could not set the user-data directory: ${error.message}`);
  }
}

function originOf(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.origin : null;
  } catch {
    return null;
  }
}

function createWindow(appOrigin) {
  const window = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 700,
    show: false,
    title: APP_TITLE,
    backgroundColor: '#ffffff',
    webPreferences: {
      // The renderer is untrusted web content as far as the main process cares, even
      // when we serve it ourselves. Keep every Electron security default on.
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      // The idle lock runs on a 1 s interval. Chromium throttles timers in hidden or
      // minimized windows, which would let an unattended app stay unlocked.
      backgroundThrottling: false,
    },
  });

  window.once('ready-to-show', () => window.show());
  window.on('closed', () => {
    mainWindow = null;
  });

  // The app never navigates or opens windows of its own. Anything else is either a
  // stale link or hostile content, so drop it rather than handing it to a browser.
  window.webContents.on('will-navigate', (event, targetUrl) => {
    if (originOf(targetUrl) !== appOrigin) event.preventDefault();
  });
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));

  return window;
}

function focusExistingWindow() {
  if (!mainWindow) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.focus();
}

async function start() {
  configureUserDataPath();

  let appUrl = APP_URL;

  if (!appUrl) {
    try {
      appUrl = (await startBackend()).url;
    } catch (error) {
      dialog.showErrorBox(
        `${APP_TITLE} could not start the backend`,
        `${error.message}\n\nLog: ${backendLogPath()}`,
      );
      app.quit();
      return;
    }
  }

  const appOrigin = originOf(appUrl);
  if (!appOrigin) {
    dialog.showErrorBox(
      `${APP_TITLE} could not start`,
      'The app address is invalid. Set IOMT_APP_URL to the backend or Vite address.',
    );
    app.quit();
    return;
  }

  mainWindow = createWindow(appOrigin);

  try {
    await mainWindow.loadURL(appUrl);
  } catch (error) {
    dialog.showErrorBox(
      `${APP_TITLE} could not load the application`,
      `${appUrl}\n\n${error.message}`,
    );
    app.quit();
  }
}

// A second launch (double-clicking the icon again) focuses the running app instead of
// starting another backend and another window.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', focusExistingWindow);
  app.whenReady().then(start);
}

// Stop the backend before the app exits. If the app is killed instead, the backend's
// --watch-stdin watchdog sees the pipe close and exits on its own.
app.on('before-quit', stopBackend);

app.on('window-all-closed', () => app.quit());
