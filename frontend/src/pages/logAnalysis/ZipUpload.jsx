import { useRef, useState } from 'react';

// File picker (click or drag and drop) plus a submit button, shared by the
// Log Analysis and Privacy Scan pages. The parent decides what to do with the selection.
//
// With allowFolder, the engineer can also pick the unzipped package folder. onSubmit then
// gets either a File (zip) or an array of Files (folder contents).
const ZipUpload = ({ buttonLabel, busyLabel, isBusy, onSubmit, onFileChange, allowFolder = false }) => {
  const zipInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const [selection, setSelection] = useState(null);
  const [isDragging, setIsDragging] = useState(false);

  const choose = (picked) => {
    if (!picked || (Array.isArray(picked) && picked.length === 0)) return;
    setSelection(picked);
    onFileChange?.(picked);
  };

  const describe = () => {
    if (!selection) return 'No file selected';
    if (Array.isArray(selection)) {
      const folder = (selection[0].webkitRelativePath || '').split('/')[0] || 'folder';
      const bytes = selection.reduce((sum, f) => sum + f.size, 0);
      return `${folder}/ (${selection.length} files, ${(bytes / 1024).toFixed(1)} KB)`;
    }
    return `${selection.name} (${(selection.size / 1024).toFixed(1)} KB)`;
  };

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
