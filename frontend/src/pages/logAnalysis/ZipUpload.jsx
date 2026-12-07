import { useRef, useState } from 'react';
import { FolderOpenIcon, UploadCloudIcon } from 'lucide-react';

const withRelativePath = (file, relativePath) => {
  const copy = new File([file], file.name, { type: file.type, lastModified: file.lastModified });
  Object.defineProperty(copy, 'relativePath', { value: relativePath });
  return copy;
};

const readDirectoryEntries = (reader) => new Promise((resolve, reject) => {
  const entries = [];
  const readBatch = () => reader.readEntries((batch) => {
    if (batch.length === 0) {
      resolve(entries);
      return;
    }
    entries.push(...batch);
    readBatch();
  }, reject);
  readBatch();
});

const readDroppedEntry = async (entry, parentPath = '') => {
  if (entry.isFile) {
    return new Promise((resolve, reject) => {
      entry.file((file) => {
        resolve([parentPath ? withRelativePath(file, `${parentPath}${file.name}`) : file]);
      }, reject);
    });
  }

  if (entry.isDirectory) {
    const entries = await readDirectoryEntries(entry.createReader());
    const files = [];
    for (const child of entries) {
      files.push(...await readDroppedEntry(child, `${parentPath}${entry.name}/`));
    }
    return files;
  }

  return [];
};

// Shared by Log Analysis and Privacy Scan; the workspace variant submits on selection.
//
// With allowFolder, the engineer can also pick the unzipped package folder. onSubmit then
// gets either a File (zip) or an array of Files (folder contents).
const ZipUpload = ({
  buttonLabel,
  busyLabel,
  isBusy,
  onSubmit,
  onFileChange,
  onDropError,
  allowFolder = false,
  variant = 'default',
}) => {
  const zipInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const [selection, setSelection] = useState(null);
  const [isDragging, setIsDragging] = useState(false);

  const choose = (picked) => {
    if (!picked || (Array.isArray(picked) && picked.length === 0)) return;
    setSelection(picked);
    onFileChange?.(picked);
    if (variant === 'workspace') onSubmit?.(picked);
  };

  const handleDrop = async (event) => {
    event.preventDefault();
    setIsDragging(false);
    if (isBusy) return;

    try {
      const entries = Array.from(event.dataTransfer.items || [])
        .map((item) => item.webkitGetAsEntry?.())
        .filter(Boolean);
      let files = Array.from(event.dataTransfer.files);
      if (entries.length) {
        files = [];
        for (const entry of entries) files.push(...await readDroppedEntry(entry));
      }
      if (files.length === 0) throw new Error('No files were found in the dropped package.');

      const zipFile = files.length === 1 && files[0].name.toLowerCase().endsWith('.zip');
      if (!entries.length && files.length > 1
        && files.every((file) => !file.webkitRelativePath && !file.relativePath)) {
        throw new Error('This browser could not read the dropped folder structure. Use “browse an unzipped folder” instead.');
      }
      choose(zipFile ? files[0] : files);
    } catch (error) {
      onDropError?.(error);
    }
  };

  const describe = () => {
    if (!selection) return 'No file selected';
    if (Array.isArray(selection)) {
      const folder = (
        selection[0].relativePath || selection[0].webkitRelativePath || ''
      ).split('/')[0] || 'folder';
      const bytes = selection.reduce((sum, f) => sum + f.size, 0);
      return `${folder}/ (${selection.length} files, ${(bytes / 1024).toFixed(1)} KB)`;
    }
    return `${selection.name} (${(selection.size / 1024).toFixed(1)} KB)`;
  };

  if (variant === 'workspace') {
    return (
      <>
        <div
          className={`analysis-drop analysis-drop-workspace ${isDragging ? 'dragging' : ''}`}
          onDragOver={(event) => {
            event.preventDefault();
            if (!isBusy) setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          role="region"
          aria-label="Drop a ZIP file or unzipped diagnostic package folder to analyze"
          aria-busy={isBusy}
        >
          <div className="analysis-drop-content">
            <span className="analysis-drop-icon" aria-hidden="true">
              <UploadCloudIcon size={24} strokeWidth={1.75} />
            </span>
            <p className="analysis-drop-title">
              Drag and drop a ZIP or unzipped folder here to analyze
            </p>
            {isBusy ? (
              <div className="analysis-drop-busy" role="status">
                <div className="progress progress-indeterminate" aria-label={busyLabel}>
                  <div className="progress-fill" />
                </div>
                <span className="analysis-drop-status">{busyLabel}</span>
              </div>
            ) : (
              <div className="analysis-drop-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => zipInputRef.current?.click()}
                  disabled={isBusy}
                >
                  Browse ZIP file
                </button>
                {allowFolder && (
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => folderInputRef.current?.click()}
                    disabled={isBusy}
                  >
                    <FolderOpenIcon size={16} strokeWidth={2} aria-hidden="true" />
                    Browse unzipped folder
                  </button>
                )}
              </div>
            )}
            {selection && !isBusy && (
              <span className="badge badge-purple analysis-drop-badge">{describe()}</span>
            )}
          </div>
        </div>
        <input
          ref={zipInputRef}
          type="file"
          accept=".zip,application/zip"
          hidden
          onChange={(event) => {
            choose(event.target.files[0]);
            event.target.value = '';
          }}
        />
        {allowFolder && (
          <input
            ref={folderInputRef}
            type="file"
            webkitdirectory=""
            directory=""
            multiple
            hidden
            onChange={(event) => {
              choose(Array.from(event.target.files));
              event.target.value = '';
            }}
          />
        )}
      </>
    );
  }

  return (
    <>
      <button
        type="button"
        className={`analysis-drop ${isDragging ? 'dragging' : ''}`}
        onClick={() => zipInputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setIsDragging(true); }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setIsDragging(false);
          choose(e.dataTransfer.files[0]);
        }}
      >
        <strong>Choose a ZIP</strong> or drag it here
        <span className="check-detail">{describe()}</span>
      </button>
      <input
        ref={zipInputRef}
        type="file"
        accept=".zip,application/zip"
        hidden
        onChange={(e) => choose(e.target.files[0])}
      />
      {allowFolder && (
        <input
          ref={folderInputRef}
          type="file"
          webkitdirectory=""
          directory=""
          multiple
          hidden
          onChange={(e) => choose(Array.from(e.target.files))}
        />
      )}

      <div className="action-row" style={{ marginTop: 'var(--eds-spacing-md)' }}>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => onSubmit(selection)}
          disabled={!selection || isBusy}
          aria-busy={isBusy}
        >
          {isBusy ? busyLabel : buttonLabel}
        </button>
        {allowFolder && (
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => folderInputRef.current?.click()}
            disabled={isBusy}
          >
            Choose unzipped folder
          </button>
        )}
      </div>
    </>
  );
};

export default ZipUpload;
