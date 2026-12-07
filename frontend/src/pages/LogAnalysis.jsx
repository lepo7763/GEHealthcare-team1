import { useEffect, useState } from 'react';
import './pages.css';

import AnalysisReport from './logAnalysis/AnalysisReport';
import NetshootReport from './logAnalysis/NetshootReport';
import UmfRtiReport from './logAnalysis/UmfRtiReport';
import { SERVICES } from './diagnostics/constants';
import ZipUpload from './logAnalysis/ZipUpload';
import { analyzeFolder, analyzeSavedPackage, analyzeZip } from './logAnalysis/analyzeZip';

const LOG_TOOL_FILTERS = {
  'container-logs': ['kubernetes'],
  'axone-logs': ['axone'],
};
const LOCAL_PACKAGE_TAB = 'local-package';
const NO_LIVE_DATA_TOOLTIP =
  'No active live data. Please run diagnostic tools first or upload a local package to analyze.';
const SERVICE_TAB_ORDER = [
  'container-logs',
  'netshoot',
  'umf-rti',
  'axone-logs',
];
const SERVICE_TABS = SERVICE_TAB_ORDER
  .map((id) => SERVICES.find((service) => service.id === id))
  .filter(Boolean);
const SERVICE_TAB_LABELS = {
  'container-logs': 'Container Log Collection',
  netshoot: 'Netshoot Network Capture',
  'umf-rti': 'UMF RTI',
  'axone-logs': 'Axone Logs',
};

// Upload a diagnostic package (the zip from Diagnostics, or that zip already extracted)
// and see an analysis for each tool in it. Works without a cluster connection, since the
// analysis only reads the uploaded files.
const LogAnalysis = ({ collectionContext }) => {
  const selectedServices = collectionContext?.services || [];
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState('');
  const [report, setReport] = useState(null);
  const [activeTabId, setActiveTabId] = useState(
    () => (collectionContext?.packageId
      ? SERVICE_TABS.find((service) => selectedServices.includes(service.id))?.id
      : null) || LOCAL_PACKAGE_TAB,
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
  const [umfSummary, setUmfSummary] = useState({
    report: null,
    error: '',
    isLoading: Boolean(collectionContext?.services?.includes('umf-rti')),
  });

  const activeService = SERVICE_TABS.find((service) => service.id === activeTabId);
  const activeServiceProgress = collectionContext?.serviceProgress?.find(
    (service) => service.id === activeTabId,
  );

  const handleTabKeyDown = (event) => {
    const enabledTabs = [
      LOCAL_PACKAGE_TAB,
      ...SERVICE_TABS
        .filter((service) => selectedServices.includes(service.id) && collectionContext?.packageId)
        .map((service) => service.id),
    ];
    const currentIndex = enabledTabs.indexOf(activeTabId);
    let nextIndex;
    if (event.key === 'ArrowRight') nextIndex = (currentIndex + 1) % enabledTabs.length;
    else if (event.key === 'ArrowLeft') {
      nextIndex = (currentIndex - 1 + enabledTabs.length) % enabledTabs.length;
    } else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = enabledTabs.length - 1;
    else return;

    event.preventDefault();
    const nextTabId = enabledTabs[nextIndex];
    setActiveTabId(nextTabId);
    document.getElementById(`log-analysis-tab-${nextTabId}`)?.focus();
  };

  useEffect(() => {
    if (!collectionContext?.packageId) return undefined;

    let cancelled = false;
    const controller = new AbortController();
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

    if (selectedServices.includes('umf-rti')) {
      fetch(
        `/api/logs/packages/${encodeURIComponent(collectionContext.packageId)}/umf-rti-summary`,
        { signal: controller.signal },
      )
        .then(async (response) => {
          const body = await response.json().catch(() => null);
          if (!response.ok) {
            throw new Error(body?.detail || `Could not load the UMF RTI summary (${response.status}).`);
          }
          if (!Array.isArray(body?.topics)) {
            throw new Error('The backend returned an invalid UMF RTI summary.');
          }
          return body;
        })
        .then((result) => {
          if (!cancelled) setUmfSummary({ report: result, error: '', isLoading: false });
        })
        .catch((summaryError) => {
          if (cancelled || summaryError.name === 'AbortError') return;
          setUmfSummary({ report: null, error: summaryError.message, isLoading: false });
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

  return (
    <div className="log-analysis-page page-stack">
      <section className="page-hero">
        <div>
          <span className="page-eyebrow">Diagnostic Artifacts</span>
          <h2 className="page-title">Log Analysis</h2>
          <p className="page-subtitle">
            Upload a diagnostic package or switch tabs to inspect collected tool results.
          </p>
        </div>
        {activeTabId === LOCAL_PACKAGE_TAB && report && (
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setReport(null)}
          >
            Analyze another package
          </button>
        )}
      </section>

      <nav
        className="log-analysis-toolbar"
        role="tablist"
        aria-label="Log analysis sources"
        onKeyDown={handleTabKeyDown}
      >
        <button
          id={`log-analysis-tab-${LOCAL_PACKAGE_TAB}`}
          type="button"
          className={`log-analysis-tab ${activeTabId === LOCAL_PACKAGE_TAB ? 'active' : ''}`}
          role="tab"
          aria-selected={activeTabId === LOCAL_PACKAGE_TAB}
          aria-controls="log-analysis-result"
          tabIndex={activeTabId === LOCAL_PACKAGE_TAB ? 0 : -1}
          onClick={() => setActiveTabId(LOCAL_PACKAGE_TAB)}
        >
          Analyze Local Package
        </button>
        {SERVICE_TABS.map((service) => {
          const enabled = Boolean(
            collectionContext?.packageId && selectedServices.includes(service.id),
          );
          const tooltip = enabled
            ? undefined
            : collectionContext?.packageId
              ? 'This tool was not selected for this collection.'
              : NO_LIVE_DATA_TOOLTIP;
          return (
            <button
              id={`log-analysis-tab-${service.id}`}
              key={service.id}
              type="button"
              className={`log-analysis-tab ${activeTabId === service.id ? 'active' : ''}`}
              role="tab"
              aria-selected={activeTabId === service.id}
              aria-controls="log-analysis-result"
              tabIndex={activeTabId === service.id ? 0 : -1}
              title={tooltip}
              disabled={!enabled}
              onClick={() => setActiveTabId(service.id)}
            >
              {SERVICE_TAB_LABELS[service.id] || service.name}
            </button>
          );
        })}
      </nav>

      <section
        id="log-analysis-result"
        className="log-analysis-result-workspace"
        role="tabpanel"
        aria-labelledby={`log-analysis-tab-${activeTabId}`}
        tabIndex={0}
      >
        {activeTabId === LOCAL_PACKAGE_TAB && (report ? (
          <div className="log-analysis-content">
            <AnalysisReport report={report} />
          </div>
        ) : (
          <section className="card log-analysis-upload-zone" aria-label="Analyze a local package">
            <ZipUpload
              variant="workspace"
              buttonLabel="Analyze"
              busyLabel="Analyzing…"
              isBusy={isAnalyzing}
              allowFolder
              onSubmit={runAnalysis}
              onFileChange={() => { setError(''); setReport(null); }}
              onDropError={(dropError) => setError(dropError.message)}
            />
            {error && (
              <div className="alert alert-error" role="alert">
                <strong>Analysis failed</strong>
                <span>{error}</span>
              </div>
            )}
          </section>
        ))}

        {activeTabId === 'netshoot' && (
          <div className="log-analysis-content">
            {pcapSummary.isLoading && (
              <section className="card" role="status" aria-busy="true">
                <h3 className="card-title">Loading network capture summary</h3>
                <p className="card-subtitle">Reading PCAP summaries from the diagnostic package…</p>
                <div className="progress progress-indeterminate" aria-label="Loading network capture summary">
                  <div className="progress-fill" />
                </div>
              </section>
            )}
            {pcapSummary.error && (
              <div className="alert alert-error" role="alert">
                <strong>Could not load PCAP summaries</strong>
                <span>{pcapSummary.error}</span>
              </div>
            )}
            {pcapSummary.report && <NetshootReport report={pcapSummary.report} />}
          </div>
        )}

        {activeTabId === 'umf-rti' && (
          <div className="log-analysis-content">
            {umfSummary.isLoading && (
              <p className="log-analysis-state" role="status">Loading UMF RTI summary…</p>
            )}
            {umfSummary.error && (
              <div className="alert alert-error" role="alert">
                <strong>Could not load the UMF RTI summary</strong>
                <span>{umfSummary.error}</span>
              </div>
            )}
            {umfSummary.report && (
              <UmfRtiReport report={umfSummary.report} packageId={collectionContext?.packageId} />
            )}
          </div>
        )}

        {LOG_TOOL_FILTERS[activeTabId] && (
          <div className="log-analysis-content">
            {collectionLog.isLoading && (
              <section className="card" role="status" aria-busy="true">
                <h3 className="card-title">Analyzing collected logs</h3>
                <p className="card-subtitle">Scanning collected logs for errors, warnings, and patterns…</p>
                <div className="progress progress-indeterminate" aria-label="Analyzing collected logs">
                  <div className="progress-fill" />
                </div>
              </section>
            )}
            {collectionLog.error && (
              <div className="alert alert-error" role="alert">
                <strong>Analysis failed</strong>
                <span>{collectionLog.error}</span>
              </div>
            )}
            {collectionLog.report && (
              <AnalysisReport
                key={activeTabId}
                report={collectionLog.report}
                toolFilter={LOG_TOOL_FILTERS[activeTabId]}
              />
            )}
          </div>
        )}

        {activeService && activeTabId !== 'netshoot' && !LOG_TOOL_FILTERS[activeTabId] && (
          <div className="log-analysis-service-info">
            <section className="log-analysis-state">
              <h2>{activeService.name}</h2>
              <p>
                {activeServiceProgress?.error
                  || 'This tool was collected, but interactive analysis is not available yet.'}
              </p>
            </section>
          </div>
        )}
      </section>
    </div>
  );
};

export default LogAnalysis;
