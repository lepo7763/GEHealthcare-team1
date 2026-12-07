// Names the engineer gave to discovered devices, saved in this browser and keyed
// by IP address so they survive a rescan.
export const DEVICE_NAMES_KEY = 'iomt-device-names';
export const MAX_NAME_LENGTH = 40;

export const cleanName = (value) =>
  String(value ?? '').replace(/\s+/g, ' ').trim().slice(0, MAX_NAME_LENGTH);

export const parseDeviceNames = (text) => {
  try {
    const raw = JSON.parse(text);
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
    return Object.fromEntries(
      Object.entries(raw)
        .map(([ip, name]) => [ip, cleanName(name)])
        .filter(([, name]) => name),
    );
  } catch {
    return {};
  }
};

export const loadDeviceNames = () => {
  try {
    return parseDeviceNames(globalThis.localStorage.getItem(DEVICE_NAMES_KEY));
  } catch {
    return {};
  }
};

// An empty name removes the override, so the detected name shows again.
export const withDeviceName = (names, ip, name) => {
  const next = { ...names };
  const cleaned = cleanName(name);
  if (cleaned) next[ip] = cleaned;
  else delete next[ip];
  return next;
};

export const saveDeviceNames = (names) => {
  try {
    globalThis.localStorage.setItem(DEVICE_NAMES_KEY, JSON.stringify(names));
  } catch {
    // Storage unavailable: the names last until the page is reloaded.
  }
};
