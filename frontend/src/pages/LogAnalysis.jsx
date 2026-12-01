import { useState } from 'react';
import './pages.css';

import AnalysisReport from './logAnalysis/AnalysisReport';
import ZipUpload from './logAnalysis/ZipUpload';
import { analyzeFolder, analyzeZip } from './logAnalysis/analyzeZip';

// Upload a diagnostic package (the zip from Diagnostics, or that zip already extracted)
// and see an analysis for each tool in it. Works without a cluster connection, since the
// analysis only reads the uploaded files.
const LogAnalysis = () => {
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState('');
  const [report, setReport] = useState(null);

  const runAnalysis = async (selection) => {
    setIsAnalyzing(true);
    setError('');
    setReport(null);
    try {
      setReport(
        Array.isArray(selection)
          ? await analyzeFolder(selection)
          : await analyzeZip(selection, selection.name),
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setIsAnalyzing(false);
    }
  };

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div>
          <span className="page-eyebrow">Diagnostic Artifacts</span>
          <h2 className="page-title">Log Analysis</h2>
          <p className="page-subtitle">
            Upload a diagnostic package to see what's wrong in each tool it collected.
          </p>
        </div>
      </section>

      <section className="card" aria-labelledby="upload-title">
        <h3 id="upload-title" className="card-title">Diagnostic package</h3>
        <p className="card-subtitle">
          The ZIP downloaded from the Diagnostics collect step, or the folder you unzipped it into.
        </p>

        <ZipUpload
          buttonLabel="Analyze"
          busyLabel="Analyzing…"
          isBusy={isAnalyzing}
          allowFolder
          onSubmit={runAnalysis}
          onFileChange={() => { setError(''); setReport(null); }}
        />

        {error && (
          <div className="alert alert-error" role="alert" style={{ marginTop: 'var(--eds-spacing-md)' }}>
            <strong>Analysis failed</strong>
            <span>{error}</span>
          </div>
        )}
      </section>

      {report && <AnalysisReport report={report} />}
    </div>
  );
};

export default LogAnalysis;
