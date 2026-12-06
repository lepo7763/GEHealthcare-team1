// Formatting helpers for the Resource Usage page.

export function formatCores(cores) {
  if (cores === null || cores === undefined) return '—';
  if (cores < 1) return `${Math.round(cores * 1000)}m`;
  return `${cores.toFixed(2)} cores`;
}

export function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return '—';
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let value = bytes;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  return `${value >= 100 || i === 0 ? Math.round(value) : value.toFixed(1)} ${units[i]}`;
}

export function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return '—';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  if (m < 60) return `${m}m ${s}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

export function percent(used, total) {
  if (!total || used === null || used === undefined) return null;
  return (used / total) * 100;
}

export function formatTime(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

// Quota resources as k8s names them -> how to show the value.
export function formatQuotaValue(resource, value) {
  if (resource.includes('memory')) return formatBytes(value);
  if (resource.includes('cpu')) return formatCores(value);
  return value === null || value === undefined ? '—' : String(Math.round(value));
}
