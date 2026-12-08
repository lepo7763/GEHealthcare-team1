// Workstation preferences, saved in this browser's localStorage. Every value read
// back is validated, so edited or outdated storage falls back to the default.
import {
  UMF_MIN_DURATION,
  UMF_MAX_DURATION,
} from '../pages/diagnostics/constants.js';
import {
  NETSHOOT_DEFAULT_SCOPE,
  NETSHOOT_SCOPES,
  NETSHOOT_MIN_DURATION,
  NETSHOOT_MAX_DURATION,
} from '../pages/diagnostics/netshootSettings.js';
import { CORE_SINCE_OPTIONS } from '../pages/diagnostics/coreDumps.js';
import { DEFAULT_PROM_SINCE, PROM_SINCE_OPTIONS } from '../pages/diagnostics/prometheus.js';
import { CUSTOM_RANGE } from '../pages/diagnostics/timeRange.js';

export const SETTINGS_KEY = 'iomt-analysis-settings';

// There is deliberately no "never" choice.
// In minutes; the first entry is 10 seconds.
export const LOCK_MINUTE_OPTIONS = [1 / 6, 1, 5, 10, 15];
export const lockDurationLabel = (minutes) => {
  if (minutes < 1) return `${Math.round(minutes * 60)} seconds`;
  return `${minutes} ${minutes === 1 ? 'minute' : 'minutes'}`;
};

// Custom dates are left out: a saved date range goes stale.
const presetsOnly = (options) => options.filter((option) => option.value !== CUSTOM_RANGE);
export const CORE_PRESETS = presetsOnly(CORE_SINCE_OPTIONS);
export const PROM_PRESETS = presetsOnly(PROM_SINCE_OPTIONS);

export const DEFAULT_SETTINGS = Object.freeze({
  lockMinutes: 5,
  host: '192.168.0.3',
  netshootDuration: '30',
  netshootScope: NETSHOOT_DEFAULT_SCOPE,
  umfDuration: '60',
  promSince: DEFAULT_PROM_SINCE,
  coreSince: '',
});

const durationError = (value, min, max) => {
  const text = String(value ?? '').trim();
  const number = Number(text);
  return text !== '' && Number.isInteger(number) && number >= min && number <= max
    ? ''
    : `Enter a whole number from ${min} to ${max}.`;
};

const hasOption = (options, value) => options.some((option) => option.value === value);

// Error message per setting; '' means the value is fine. A blank host is allowed
// and leaves the Connect step empty.
const VALIDATORS = {
  lockMinutes: (v) => (LOCK_MINUTE_OPTIONS.includes(v) ? '' : 'Choose an auto-lock time.'),
  host: (v) =>
    typeof v === 'string' && v.trim().length <= 253 && !/\s/.test(v.trim())
      ? ''
      : 'Enter an IP address or hostname without spaces.',
  netshootDuration: (v) => durationError(v, NETSHOOT_MIN_DURATION, NETSHOOT_MAX_DURATION),
  netshootScope: (v) => (hasOption(NETSHOOT_SCOPES, v) ? '' : 'Choose a capture scope.'),
  umfDuration: (v) => durationError(v, UMF_MIN_DURATION, UMF_MAX_DURATION),
  promSince: (v) => (hasOption(PROM_PRESETS, v) ? '' : 'Choose a time window.'),
  coreSince: (v) => (hasOption(CORE_PRESETS, v) ? '' : 'Choose a time window.'),
};

export const validateSettings = (settings) =>
  Object.fromEntries(
    Object.entries(VALIDATORS)
      .map(([key, validate]) => [key, validate(settings[key])])
      .filter(([, message]) => message),
  );

export const sanitizeSettings = (raw) =>
  Object.fromEntries(
    Object.entries(DEFAULT_SETTINGS).map(([key, fallback]) => {
      const value = raw?.[key];
      return [key, value !== undefined && !VALIDATORS[key](value) ? value : fallback];
    }),
  );

export const parseSettings = (text) => {
  try {
    return sanitizeSettings(JSON.parse(text));
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
};

const listeners = new Set();
let current = null;

const read = () => {
  try {
    return parseSettings(globalThis.localStorage.getItem(SETTINGS_KEY));
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
};

// Returns the same object until the settings change (useSyncExternalStore needs that).
export const getSettings = () => {
  current ??= read();
  return current;
};

// Applies the settings right away. Returns false if the browser could not store
// them, in which case they last only until the page is reloaded.
export const saveSettings = (settings) => {
  current = sanitizeSettings({ ...settings, host: String(settings.host ?? '').trim() });
  let stored = true;
  try {
    globalThis.localStorage.setItem(SETTINGS_KEY, JSON.stringify(current));
  } catch {
    stored = false;
  }
  listeners.forEach((listener) => listener());
  return stored;
};

export const subscribeSettings = (listener) => {
  listeners.add(listener);
  // Picks up changes saved in another tab.
  const onStorage = (event) => {
    if (event.key !== SETTINGS_KEY && event.key !== null) return;
    current = null;
    listener();
  };
  globalThis.window?.addEventListener('storage', onStorage);
  return () => {
    listeners.delete(listener);
    globalThis.window?.removeEventListener('storage', onStorage);
  };
};

// Keep the diagnostic-package download preferences available alongside
// workstation settings; DiagnosticPackages still uses this legacy API.
export const DOWNLOAD_PATH_KEY = 'iomt-download-path';
export const ASK_LOCATION_KEY = 'iomt-ask-location';
export const DEFAULT_DOWNLOAD_PATH = 'Downloads';

export function getDownloadPath() {
  try {
    if (typeof localStorage !== 'undefined') {
      return localStorage.getItem(DOWNLOAD_PATH_KEY) || DEFAULT_DOWNLOAD_PATH;
    }
  } catch {
    // Use the default when browser storage is unavailable.
  }
  return DEFAULT_DOWNLOAD_PATH;
}

export function setDownloadPath(path) {
  const value = path?.trim() || DEFAULT_DOWNLOAD_PATH;
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(DOWNLOAD_PATH_KEY, value);
    }
    if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
      window.dispatchEvent(
        new CustomEvent('iomt-settings-updated', {
          detail: { downloadPath: value },
        }),
      );
    }
  } catch {
    return DEFAULT_DOWNLOAD_PATH;
  }
  return value;
}

export function getAlwaysAskLocation() {
  try {
    return typeof localStorage !== 'undefined'
      && localStorage.getItem(ASK_LOCATION_KEY) === 'true';
  } catch {
    return false;
  }
}

export function setAlwaysAskLocation(alwaysAsk) {
  const value = Boolean(alwaysAsk);
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(ASK_LOCATION_KEY, value ? 'true' : 'false');
    }
    if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
      window.dispatchEvent(
        new CustomEvent('iomt-settings-updated', {
          detail: { alwaysAskLocation: value },
        }),
      );
    }
  } catch {
    return false;
  }
  return value;
}

export async function saveBlobFile(blob, filename) {
  if (
    getAlwaysAskLocation()
    && typeof window !== 'undefined'
    && typeof window.showSaveFilePicker === 'function'
  ) {
    try {
      const extension = filename.split('.').pop() || 'zip';
      const handle = await window.showSaveFilePicker({
        suggestedName: filename,
        types: [{
          description: `${extension.toUpperCase()} File`,
          accept: { 'application/octet-stream': [`.${extension}`] },
        }],
      });
      const writable = await handle.createWritable();
      await writable.write(blob);
      await writable.close();
      return { success: true, method: 'picker', name: handle.name };
    } catch (error) {
      if (error.name === 'AbortError') return { success: false, aborted: true };
      console.warn('Native save picker failed, falling back to download:', error);
    }
  }

  if (typeof document !== 'undefined') {
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }

  return {
    success: true,
    method: 'download',
    name: filename,
    path: getDownloadPath(),
  };
}
