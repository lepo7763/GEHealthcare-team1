import { useEffect, useRef, useState } from 'react';
import './pages.css';

import { DEFAULT_CMS_PARAMS, toCmsQuery } from './diagnostics/cmsParams';
import {
  STEPS,
  STEP_INFO,
  SERVICES,
  RUNNING_STATUSES,
  FALLBACK_UMF_DOMAINS,
} from './diagnostics/constants';
import { getSettings } from '../lib/settings';
import Step1Connect from './diagnostics/Step1Connect';
import Step2Configure from './diagnostics/Step2Configure';
import Step3Review from './diagnostics/Step3Review';
import Step4Collect from './diagnostics/Step4Collect';
import PcapSummaryReport from './diagnostics/PcapSummaryReport';
import { EMPTY_CUSTOM_RANGE, sinceIso, untilIso } from './diagnostics/timeRange';
import { DEFAULT_AXONE_PARAMS, toAxoneQuery } from './diagnostics/axoneParams';

// # GEHealthcare-team1
// The color requrements:
// - "Compassion Purple" (Pantone 267 C, RGB 96/34/166, CMYK 81/99/0/0)
// - "White" (RGB 255/255/255, CMYK 0/0/0/0)
// - "Cool Gray" (Pantone Cool Gray 1 C, RGB 228/228/228, CMYK 0/0/0/10)
// Font requirement: "Inter" system-ui, Avenir, Helvetica, Arial, sans-serif

// FastAPI sends `detail` as a string for our own errors, but as a list of
// { loc, msg } objects for request validation errors (422).
const formatErrorDetail = (detail) => {
  if (!Array.isArray(detail)) return String(detail);
  return detail
    .map((item) => {
      const field = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : '';
      const message = item?.msg || 'Invalid value';
      return field ? `${field}: ${message}` : message;
    })
    .join('; ');
};

const Diagnostics = ({ onNavigate }) => {
  // Saved defaults from the Settings page, read when this page opens.
  const [defaults] = useState(getSettings);
  const [host, setHost] = useState(defaults.host);
  const [step, setStep] = useState(1);
  // idle -> checking -> done
  const [phase, setPhase] = useState('idle');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState([]);

  // UMF RTI capture settings (Step 2). Domain options come from the backend so they
  // stay in sync with the domains it accepts; the fallback mirrors its defaults.
  const [umfDomain, setUmfDomain] = useState(defaults.umfDomain);
  const [umfDuration, setUmfDuration] = useState(defaults.umfDuration);
  const [umfDomainOptions, setUmfDomainOptions] = useState(FALLBACK_UMF_DOMAINS);

  // Netshoot capture duration (seconds).
  const [netshootDuration, setNetshootDuration] = useState(defaults.netshootDuration);
  const [netshootScope, setNetshootScope] = useState(defaults.netshootScope);
  // Axone log export filters (Step 2): scope, device, time range, event category.
  const [axoneParams, setAxoneParams] = useState(DEFAULT_AXONE_PARAMS);

  // CMS snapshot time range.
  const [cmsParams, setCmsParams] = useState(DEFAULT_CMS_PARAMS);
  // Core dump filters (Step 2) and the node listing that previews them.
  const [coreSinceHours, setCoreSinceHours] = useState(defaults.coreSince);
  const [coreCustomRange, setCoreCustomRange] = useState(EMPTY_CUSTOM_RANGE);
  // status: idle | loading | done | error
  const [corePreview, setCorePreview] = useState({ status: 'idle', data: null, error: '' });
  const corePreviewAbortRef = useRef(null);

  // Prometheus time window (Step 2).
  const [promSinceHours, setPromSinceHours] = useState(defaults.promSince);
  const [promCustomRange, setPromCustomRange] = useState(EMPTY_CUSTOM_RANGE);

  // Collection (Step 4) state.
  const [collect, setCollect] = useState(null);
  const [collectError, setCollectError] = useState('');
  const cancelRef = useRef(null);
  const [download, setDownload] = useState(null);
  const [pcapSummary, setPcapSummary] = useState({
    packageId: null,
    report: null,
    error: '',
    isLoading: false,
  });
  const pollRef = useRef(null);
  const abortRef = useRef(null);
  const pcapSummaryAbortRef = useRef(null);

  const isChecking = phase === 'checking';
  const netshootSelected = selected.includes('netshoot');
  const info = STEP_INFO[step] || STEP_INFO[1];

  const stopPolling = () => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const pollProgress = () => {
    fetch('/api/logs/progress')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!data) return;
        setCollect((previous) =>
          previous && JSON.stringify(previous) === JSON.stringify(data) ? previous : data,
        );
      })
      .catch(() => {
        /* keep polling */
      });
  };

  const startPolling = () => {
    stopPolling();
    pollRef.current = setInterval(pollProgress, 600);
  };

  const startCollection = async () => {
    setCollectError('');
    setCollect(null);
    setDownload(null);

    // A cancel from the Back button may still be finishing on the server.
    if (cancelRef.current) {
      await cancelRef.current;
      cancelRef.current = null;
    }

    // Attach to a run that's already in progress instead of starting a second.
    let current = null;
    try {
      const res = await fetch('/api/logs/progress');
      if (res.ok) current = await res.json();
    } catch {
      /* ignore — fall through and try to start */
    }
    if (current) setCollect(current);
    if (current && RUNNING_STATUSES.includes(current.status)) {
      startPolling();
      return;
    }

    const params = new URLSearchParams();
    selected.forEach((serviceId) => params.append('services', serviceId));
    if (selected.includes('axone-logs')) {
      // Re-validate right before sending; the backend validates again too.
      try {
        toAxoneQuery(axoneParams).forEach((value, key) => params.set(key, value));
      } catch (e) {
        setCollectError(e.message);
        return;
      }
    }
    if (selected.includes('cms')) {
      try {
        toCmsQuery(cmsParams).forEach((value, key) => {
          params.set(key, value);
        });
      } catch (e) {
        setCollectError(e.message);
        return;
      }
    }
    if (selected.includes('umf-rti')) {
      params.set('umf_domain_id', String(umfDomain));
      params.set('umf_duration_seconds', String(umfDuration).trim());
    }
    if (selected.includes('netshoot')) {
      params.set(
        'netshoot_duration_seconds',
        String(netshootDuration).trim()
      );
      params.set('netshoot_scope', netshootScope);
    }
    if (selected.includes('core-dumps')) {
      const since = sinceIso(coreSinceHours, Date.now(), coreCustomRange);
      if (since) params.set('core_since', since);
      const until = untilIso(coreSinceHours, coreCustomRange);
      if (until) params.set('core_until', until);
    }
    if (selected.includes('prometheus')) {
      const since = sinceIso(promSinceHours, Date.now(), promCustomRange);
      if (since) params.set('prom_since', since);
      const until = untilIso(promSinceHours, promCustomRange);
      if (until) params.set('prom_until', until);
    }

    const controller = new AbortController();
    abortRef.current = controller;

    // The backend builds the package on its disk and answers with a link to it, so
    // the browser downloads it like any file (straight to disk, any size).
    fetch(`/api/logs/packages?${params.toString()}`, {
      method: 'POST',
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) {
          let detail = `Collection failed (${res.status}).`;
          try {
            const body = await res.json();
            if (body?.detail) detail = formatErrorDetail(body.detail);
          } catch {
            /* non-JSON error body */
          }
          throw new Error(detail);
        }
        return res.json();
      })
      .then((pkg) => {
        stopPolling();
        pollProgress();
        setDownload({
          id: pkg.id,
          url: pkg.url,
          filename: pkg.filename,
          sizeBytes: pkg.size_bytes,
        });
      })
      .catch((e) => {
        if (e.name === 'AbortError') return;
        stopPolling();
        setCollectError(e.message || 'Collection failed.');
      });

    startPolling();
  };

  // GET a node listing (core files, TSDB blocks) into one of the preview states.
  const loadPreview = (url, abortRef, setPreview) => {
    if (abortRef.current) abortRef.current.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setPreview((prev) => ({ ...prev, status: 'loading', error: '' }));
    fetch(url, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          let detail = `Request failed (${res.status})`;
          try {
            const body = await res.json();
            if (body?.detail) detail = formatErrorDetail(body.detail);
          } catch {
            /* non-JSON error body */
          }
          throw new Error(detail);
        }
        return res.json();
      })
      .then((data) => {
        setPreview({ status: 'done', data, error: '' });
      })
      .catch((e) => {
        if (e.name === 'AbortError') return;
        setPreview((prev) => ({ ...prev, status: 'error', error: e.message }));
      });
  };

  const loadCorePreview = () => loadPreview('/api/core-dumps', corePreviewAbortRef, setCorePreview);

  // Load the UMF RTI domain options once.
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/umf-rti/domains', { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : null))
      .then((options) => {
        if (Array.isArray(options) && options.length > 0) setUmfDomainOptions(options);
      })
      .catch(() => {
        /* keep the fallback list */
      });
    return () => controller.abort();
  }, []);

  // Stop polling and abort any in-flight request if the page is left.
  useEffect(() => {
    return () => {
      stopPolling();
      if (abortRef.current) abortRef.current.abort();
      // These refs are stable for the component's lifetime. Reading .current in the
      // cleanup is intentional: it aborts whichever request is in flight at unmount,
      // not one captured when the effect was set up.
      // eslint-disable-next-line react-hooks/exhaustive-deps
      if (corePreviewAbortRef.current) corePreviewAbortRef.current.abort();
      if (pcapSummaryAbortRef.current) pcapSummaryAbortRef.current.abort();
    };
  }, []);

  const analyzePcapSummary = async () => {
    if (!download?.id) return;
    if (pcapSummary.packageId === download.id && pcapSummary.isLoading) return;

    if (pcapSummaryAbortRef.current) pcapSummaryAbortRef.current.abort();
    const controller = new AbortController();
    pcapSummaryAbortRef.current = controller;

    setPcapSummary({
      packageId: download.id,
      report: null,
      error: '',
      isLoading: true,
    });
    try {
      const response = await fetch(
        `/api/logs/packages/${encodeURIComponent(download.id)}/netshoot-summary`,
        { signal: controller.signal },
      );
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(body?.detail || `Could not load PCAP summaries (${response.status}).`);
      }
      if (!Array.isArray(body?.captures)) {
        throw new Error('The backend returned an invalid PCAP summary.');
      }
      setPcapSummary({
        packageId: download.id,
        report: body,
        error: '',
        isLoading: false,
      });
    } catch (err) {
      if (controller.signal.aborted) return;
      setPcapSummary({
        packageId: download.id,
        report: null,
        error: err.message || 'Could not load PCAP summaries.',
        isLoading: false,
      });
    }
  };

  const toggleService = (id) => {
    // Scan the node the first time Core Dumps is selected.
    if (id === 'core-dumps' && !selected.includes(id) && corePreview.status === 'idle') {
      loadCorePreview();
    }
    setSelected((prev) =>
      prev.includes(id) ? prev.filter((serviceId) => serviceId !== id) : [...prev, id],
    );
  };

  const selectedServices = SERVICES.filter((service) => selected.includes(service.id));
  const pcapSummaryForCurrentPackage = pcapSummary.packageId === download?.id;

  const resetCheck = () => {
    setPhase('idle');
    setResult(null);
    setError('');
  };

  const handleCheck = async () => {
    setPhase('checking');
    setResult(null);
    setError('');

    try {
      const response = await fetch('/api/environments/check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ host: host.trim() }),
      });

      if (!response.ok) {
        let detail = `Request failed (${response.status}).`;
        try {
          const body = await response.json();
          if (body?.detail) {
            detail =
              typeof body.detail === 'string'
                ? body.detail
                : body.detail.map?.((d) => d.msg).join(', ') || JSON.stringify(body.detail);
          }
        } catch {
          // Non-JSON error body; keep the generic message.
        }
        throw new Error(detail);
      }

      const data = await response.json();
      setResult(data);
      setPhase('done');
      if (data.ok) {
        setStep(2);
      }
    } catch (e) {
      setError(e.message || 'Could not reach the analysis tool backend.');
      setPhase('done');
    }
  };

  // Back from the Collect step: leave right away and stop the run in the background
  // (server-side too, so its collector pods get cleaned up). startCollection waits for
  // that to finish before starting a new run, so it never attaches to the old one.
  const handleBackFromCollect = () => {
    stopPolling();
    if (abortRef.current) abortRef.current.abort();
    abortRef.current = null;
    cancelRef.current = (async () => {
      try {
        // Each call returns once the server is idle, or after ~30 s if it is stuck in a
        // long cluster call; keep asking until it is really idle.
        for (let attempt = 0; attempt < 6; attempt += 1) {
          const res = await fetch('/api/logs/cancel', { method: 'POST' });
          const body = res.ok ? await res.json() : null;
          if (!body || !body.running) break;
        }
      } catch {
        /* best effort */
      }
    })();
    setCollect(null);
    setCollectError('');
    setDownload(null);
    setStep(3);
  };

  const handleBackToConnect = () => {
    setStep(1);
    resetCheck();
  };

  return (
    <div className="page-stack">
      <section className="page-header-compact">
        <h2 className="page-title-sm">{info.title}</h2>
        <p className="page-subtitle-sm">{info.subtitle}</p>
      </section>

      <ol className="stepper">
        {STEPS.map((label, i) => (
          <li key={label} className={i === step - 1 ? 'step active' : 'step'}>
            <span className="step-num">{i + 1}</span>
            {label}
          </li>
        ))}
      </ol>

      <div className="step-panel" key={step}>
        {step === 1 && (
          <Step1Connect
            host={host}
            setHost={setHost}
            phase={phase}
            result={result}
            error={error}
            isChecking={isChecking}
            onCheck={handleCheck}
          />
        )}

        {step === 2 && (
          <Step2Configure
            selected={selected}
            onToggleService={toggleService}
            umfDomain={umfDomain}
            setUmfDomain={setUmfDomain}
            umfDuration={umfDuration}
            setUmfDuration={setUmfDuration}
            umfDomainOptions={umfDomainOptions}
            netshootDuration={netshootDuration}
            setNetshootDuration={setNetshootDuration}
            netshootScope={netshootScope}
            setNetshootScope={setNetshootScope}
            axoneParams={axoneParams}
            setAxoneParams={setAxoneParams}
            cmsParams={cmsParams}
            setCmsParams={setCmsParams}
            coreSinceHours={coreSinceHours}
            setCoreSinceHours={setCoreSinceHours}
            coreCustomRange={coreCustomRange}
            setCoreCustomRange={setCoreCustomRange}
            promSinceHours={promSinceHours}
            setPromSinceHours={setPromSinceHours}
            promCustomRange={promCustomRange}
            setPromCustomRange={setPromCustomRange}
            onBack={handleBackToConnect}
            onContinue={() => setStep(3)}
          />
        )}

        {step === 3 && (
          <Step3Review
            result={result}
            selectedServices={selectedServices}
            umfDomain={umfDomain}
            umfDuration={umfDuration}
            netshootDuration={netshootDuration}
            netshootScope={netshootScope}
            axoneParams={axoneParams}
            cmsParams={cmsParams}
            coreFilters={{
              sinceHours: coreSinceHours,
              customRange: coreCustomRange,
            }}
            corePreview={corePreview}
            promFilters={{ sinceHours: promSinceHours, customRange: promCustomRange }}
            onEditConnection={() => setStep(1)}
            onEditServices={() => setStep(2)}
            onBack={() => setStep(2)}
            onStart={() => {
              setStep(4);
              startCollection();
            }}
          />
        )}

        {step === 4 && (
          <Step4Collect
            collect={collect}
            collectError={collectError}
            download={download}
            selectedServices={selected}
            serviceProgress={collect?.services || []}
            onBack={handleBackFromCollect}
            onNavigate={onNavigate}
          />
        )}

        {step === 4 && netshootSelected && download && (
          pcapSummaryForCurrentPackage && pcapSummary.report ? (
            <PcapSummaryReport report={pcapSummary.report} />
          ) : (
            <section className="section-narrow pcap-summary" aria-live="polite">
              <div className="card">
                <h3 className="card-title">Network capture overview</h3>
                <p className="card-subtitle">
                  Review protocol, endpoint, TCP, and DNS summaries for the collected PCAPs.
                </p>
                {pcapSummaryForCurrentPackage && pcapSummary.error && (
                  <div className="alert alert-error" role="alert">
                    <strong>Could not load PCAP summaries</strong>
                    <span>{pcapSummary.error}</span>
                  </div>
                )}
                <div className="action-row">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={analyzePcapSummary}
                    disabled={pcapSummaryForCurrentPackage && pcapSummary.isLoading}
                    aria-busy={pcapSummaryForCurrentPackage && pcapSummary.isLoading}
                  >
                    {pcapSummaryForCurrentPackage && pcapSummary.isLoading && (
                      <span className="btn-spinner" aria-hidden="true" />
                    )}
                    {pcapSummaryForCurrentPackage && pcapSummary.isLoading
                      ? 'Loading summary…'
                      : 'Show Summary'}
                  </button>
                </div>
              </div>
            </section>
          )
        )}
      </div>
    </div>
  );
};

export default Diagnostics;