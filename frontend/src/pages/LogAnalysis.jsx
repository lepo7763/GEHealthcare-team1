import { useEffect, useState } from 'react';
import './pages.css';

import AnalysisReport from './logAnalysis/AnalysisReport';
import PcapSummaryReport from './diagnostics/PcapSummaryReport';
import { SERVICES } from './diagnostics/constants';
import ZipUpload from './logAnalysis/ZipUpload';
import { analyzeFolder, analyzeSavedPackage, analyzeZip } from './logAnalysis/analyzeZip';

const LOG_TOOL_FILTERS = {
  'container-logs': ['kubernetes'],
  'axone-logs': ['axone'],
};

// Upload a diagnostic package (the zip from Diagnostics, or that zip already extracted)
// and see an analysis for each tool in it. Works without a cluster connection, since the
// analysis only reads the uploaded files.
const LogAnalysis = ({ collectionContext }) => {
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState('');
  const [report, setReport] = useState(null);
  const [activeServiceId, setActiveServiceId] = useState(
    () => collectionContext?.services?.[0] || '',
  );
  const [collectionLog, setCollectionLog] = useState({
    report: null,
    error: '',
    isLoading: Boolean(
      collectionContext?.services?.some((id) => LOG_TOOL_FILTERS[id]),
    ),
  });
  const [pcapSummary, setPcapSummary] = useState({
    report: null,
    error: '',
    isLoading: Boolean(collectionContext?.services?.includes('netshoot')),
  });

  const collectionTools = collectionContext
    ? SERVICES.filter((service) => collectionContext.services?.includes(service.id))
    : [];
  const activeTool =
    collectionTools.find((service) => service.id === activeServiceId) || collectionTools[0];

  useEffect(() => {
    if (!collectionContext?.packageId) return undefined;

    let cancelled = false;
    const controller = new AbortController();
    const selectedServices = collectionContext.services || [];
    const hasLogResults = selectedServices.some((id) => LOG_TOOL_FILTERS[id]);

    if (hasLogResults) {
      analyzeSavedPackage(collectionContext.packageId, controller.signal)
        .then((result) => {
          if (!cancelled) setCollectionLog({ report: result, error: '', isLoading: false });
        })
        .catch((analysisError) => {
          if (cancelled || analysisError.name === 'AbortError') return;
          setCollectionLog({
            report: null,
            error: analysisError.message,
            isLoading: false,
          });
        });
    }

    if (selectedServices.includes('netshoot')) {
      fetch(
        `/api/logs/packages/${encodeURIComponent(collectionContext.packageId)}/netshoot-summary`,
        { signal: controller.signal },
      )
        .then(async (response) => {
          const body = await response.json().catch(() => null);
          if (!response.ok) {
            throw new Error(body?.detail || `Could not load PCAP summaries (${response.status}).`);
          }
          if (!Array.isArray(body?.captures)) {
            throw new Error('The backend returned an invalid PCAP summary.');
          }
          return body;
        })
        .then((result) => {
          if (!cancelled) setPcapSummary({ report: result, error: '', isLoading: false });
        })
        .catch((summaryError) => {
          if (cancelled || summaryError.name === 'AbortError') return;
          setPcapSummary({
            report: null,
            error: summaryError.message,
            isLoading: false,
          });
        });
    }

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [collectionContext]);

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

  const uploadPanel = (
    <section className="card" aria-labelledby="upload-title">
      <h3 id="upload-title" className="card-title">Analyze existing package</h3>
      <p className="card-subtitle">
        Upload a ZIP or choose an unzipped folder to analyze an existing package.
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
  );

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

      {collectionContext ? (
        <>
          <div className="collection-analysis-controls">
            <section className="card" aria-labelledby="collection-tools-title">
              <h3 id="collection-tools-title" className="card-title">Tools in this collection</h3>
              <p className="card-subtitle">Select a tool to view its results.</p>
              {collectionTools.length > 0 ? (
                <div className="collection-result-tabs" role="group" aria-label="Collected tools">
                  {collectionTools.map((service) => (
                    <button
                      key={service.id}
                      type="button"
                      className={`collection-result-tab ${activeTool?.id === service.id ? 'active' : ''}`}
                      aria-pressed={activeTool?.id === service.id}
                      onClick={() => setActiveServiceId(service.id)}
                    >
                      {service.name}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="check-detail">No tools were selected for this collection.</p>
              )}
            </section>
            {uploadPanel}
          </div>

          {activeTool?.id === 'netshoot' && (
            <section aria-live="polite">
              {pcapSummary.isLoading && (
                <div className="card" role="status">Loading network capture summary…</div>
              )}
              {pcapSummary.error && (
                <div className="alert alert-error" role="alert">
                  <strong>Could not load PCAP summaries</strong>
                  <span>{pcapSummary.error}</span>
                </div>
              )}
              {pcapSummary.report && <PcapSummaryReport report={pcapSummary.report} />}
            </section>
          )}

          {activeTool && LOG_TOOL_FILTERS[activeTool.id] && (
            <section aria-live="polite">
              {collectionLog.isLoading && (
                <div className="card" role="status">Analyzing collected logs…</div>
              )}
              {collectionLog.error && (
                <div className="alert alert-error" role="alert">
                  <strong>Log analysis failed</strong>
                  <span>{collectionLog.error}</span>
                </div>
              )}
              {collectionLog.report && (
                <AnalysisReport
                  key={activeTool.id}
                  report={collectionLog.report}
                  toolFilter={LOG_TOOL_FILTERS[activeTool.id]}
                />
              )}
            </section>
          )}

          {activeTool && activeTool.id !== 'netshoot' && !LOG_TOOL_FILTERS[activeTool.id] && (
            <section className="card" aria-live="polite">
              <h3 className="card-title">{activeTool.name}</h3>
              <p className="check-detail">
                {collectionContext.serviceProgress?.find((service) => service.id === activeTool.id)?.error
                  || 'This tool was collected, but interactive analysis is not available yet.'}
              </p>
            </section>
          )}

          {report && (
            <section aria-labelledby="uploaded-report-title">
              <h3 id="uploaded-report-title" className="card-title">Uploaded package results</h3>
              <AnalysisReport report={report} />
            </section>
          )}
        </>
      ) : (
        <>
          {uploadPanel}
          {report && <AnalysisReport report={report} />}
        </>
      )}
    </div>
  );
};

export default LogAnalysis;
