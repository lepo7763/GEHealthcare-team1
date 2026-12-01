import { useState } from 'react';

import AxoneReport from './AxoneReport';
import KubernetesReport from './KubernetesReport';

// Renders the AnalysisReport returned by POST /api/analysis/zip or /folder.
// The backend analyzes every tool it finds in the package; the engineer picks which
// tools to look at here. Add a tool by giving it an entry in TOOLS (id = report field).
const TOOLS = [
  { id: 'axone', label: 'Axone', Component: AxoneReport },
  { id: 'kubernetes', label: 'Kubernetes containers', Component: KubernetesReport },
];

// Package folders with no analyzer yet, named so the engineer knows they weren't read
const PENDING_LABELS = {
  cms: 'CMS',
  'core-dumps': 'Core dumps',
  firewall: 'Firewall',
  netshoot: 'Netshoot',
  prometheus: 'Prometheus',
  umf_rti: 'UMF/RTI',
};

const AnalysisReport = ({ report }) => {
  const detected = TOOLS.filter((t) => report.tools_detected.includes(t.id) && report[t.id]);
  const [shown, setShown] = useState(() => new Set(detected.map((t) => t.id)));

  const pending = [
    ...new Set(
      report.skipped_files
        .map((f) => f.split('/')[0])
        .filter((folder) => PENDING_LABELS[folder]),
    ),
  ];
  const problems = [
    ...report.collection_errors.map((e) => ({
      key: `c-${e.namespace}/${e.pod}/${e.container}`,
      where: `${e.namespace}/${e.pod}/${e.container}`,
      text: `Not collected: ${e.reason}${e.status ? ` (${e.status})` : ''}`,
    })),
    ...report.skipped_files.map((f) => ({ key: `s-${f}`, where: '', text: `Skipped: ${f}` })),
  ];

  const toggle = (id) =>
    setShown((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="page-stack">
      <section className="card" aria-labelledby="tools-title">
        <h3 id="tools-title" className="card-title">Tools in this package</h3>
        <p className="card-subtitle">
          Every tool below was analyzed. Choose which ones to show.
          {report.collected_at && ` Collected ${new Date(report.collected_at).toLocaleString()}.`}
        </p>
        <div className="tool-chips" role="group" aria-label="Tools to show">
          {detected.map((t) => (
            <button
              key={t.id}
              type="button"
              className={`tool-chip ${shown.has(t.id) ? 'selected' : ''}`}
              aria-pressed={shown.has(t.id)}
              onClick={() => toggle(t.id)}
            >
              <span className="tool-chip-check" aria-hidden="true">{shown.has(t.id) ? '✓' : ''}</span>
              {t.label}
            </button>
          ))}
          {pending.map((folder) => (
            <span key={folder} className="tool-chip disabled" title="Collected, but there is no analyzer for it yet">
              {PENDING_LABELS[folder]} · not analyzed yet
            </span>
          ))}
        </div>
        {detected.length === 0 && (
          <p className="check-detail" style={{ marginTop: 'var(--eds-spacing-sm)' }}>
            No tool logs could be analyzed. See what was not collected below.
          </p>
        )}
      </section>

      {detected
        .filter((t) => shown.has(t.id))
        .map(({ id, label, Component }) => (
          <section key={id} className="tool-section" aria-label={label}>
            <h2 className="tool-section-title">{label}</h2>
            <Component report={report[id]} />
          </section>
        ))}

      {problems.length > 0 && (
        <section className="card" aria-labelledby="problems-title">
          <h3 id="problems-title" className="card-title">Could not collect / skipped</h3>
          <ul className="check-list">
            {problems.map((p) => (
              <li key={p.key}>
                <div>
                  {p.where && <span className="check-title mono">{p.where}</span>}
                  <span className="check-detail" style={{ display: 'block' }}>{p.text}</span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
};

export default AnalysisReport;
