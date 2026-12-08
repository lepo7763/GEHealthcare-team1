// Sends a diagnostic package to one of the /api/analysis endpoints and returns the JSON report.
// Throws an Error with a readable message so callers can show it in an alert.
async function post(path, form, signal) {
  let response;
  try {
    response = await fetch(path, { method: 'POST', body: form, signal });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('Could not reach the backend. Is it running on port 8000?', {
      cause: error,
    });
  }

  const body = await response.json().catch(() => null);
  if (!response.ok) {
    // 400 from our own checks has a string detail; 422 from FastAPI validation has a list
    const detail = typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status})`;
    throw new Error(detail);
  }
  return body;
}

function postZip(path, file, filename) {
  // Field name must be "file" to match the UploadFile parameter in log_analysis/router.py
  const form = new FormData();
  form.append('file', file, filename);
  return post(path, form);
}

// Top-level package folders the backend has an analyzer for (see log_analysis/analyzers).
// Add a folder here when its analyzer lands.
const ANALYZED_FOLDERS = ['axone', 'logs', 'netshoot', 'umf_rti'];
export const NO_SUPPORTED_LOGS_MESSAGE =
  'No supported logs found. Expected axone/*.csv, logs/<namespace>/<pod>/<container>.log, Netshoot capture archives under netshoot/, or UMF RTI results under umf_rti/.';

const splitPath = (file) => (file.relativePath || file.webkitRelativePath || file.name).split('/');

// How many leading folders to drop so paths start at the package root. The browser includes
// the picked folder's own name ("diagnostics-.../axone/x.csv"), and the package may sit a
// level deeper still, so find the shallowest known package folder.
function packageDepth(files) {
  let depth = Infinity;
  for (const file of files) {
    const parts = splitPath(file);
    const i = parts.findIndex((part, j) => ANALYZED_FOLDERS.includes(part) && j < parts.length - 1);
    if (i !== -1) depth = Math.min(depth, i);
  }
  return depth;
}

// The UMF RTI analyzer only reads metadata, so recorded samples (possible patient data)
// are never uploaded from a folder.
const UMF_RTI_FILES = [
  'umf_rti/summary.json',
  'umf_rti/ERROR.txt',
  'umf_rti/discovery.xml',
  'umf_rti/recording/discovery.db',
];

// Paths relative to the package root for the files an analyzer wants; others are left out.
export function packageFiles(files) {
  const list = Array.from(files);
  const depth = packageDepth(list);
  if (depth === Infinity) return [];
  return list
    .map((file) => ({ file, path: splitPath(file).slice(depth).join('/') }))
    .filter(({ path }) => path === 'manifest.json' || ANALYZED_FOLDERS.includes(path.split('/')[0]))
    .filter(({ path }) => !path.startsWith('umf_rti/') || UMF_RTI_FILES.includes(path));
}

export const analyzeZip = (file, filename = 'logs.zip') =>
  postZip('/api/analysis/zip', file, filename);

export const analyzeSavedPackage = (packageId, signal) =>
  post(`/api/analysis/packages/${encodeURIComponent(packageId)}`, undefined, signal);

// files: the FileList/array from a folder picker (<input webkitdirectory>)
export const analyzeFolder = (files) => {
  const selected = packageFiles(files);
  if (selected.length === 0) {
    return Promise.reject(new Error(NO_SUPPORTED_LOGS_MESSAGE));
  }
  const form = new FormData();
  for (const { file, path } of selected) {
    form.append('files', file, file.name);
    form.append('paths', path);
  }
  return post('/api/analysis/folder', form);
};

export const scanZipForPrivacy = (file, filename = 'logs.zip') =>
  postZip('/api/analysis/privacy', file, filename);
