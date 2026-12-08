import { useState } from 'react';
import { ChevronRightIcon } from 'lucide-react';

import AxoneReport from './AxoneReport';
import KubernetesReport from './KubernetesReport';
import NetshootReport from './NetshootReport';
import UmfRtiReport from './UmfRtiReport';
import { NO_SUPPORTED_LOGS_MESSAGE } from './analyzeZip';

const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`;

// The numbers shown on a tool's row while it is collapsed. tone: 'error' | 'warning' | undefined
const axoneSummary = (r) => {
  const errors = r.services.reduce((sum, s) => sum + s.error, 0);
  const warnings = r.services.reduce((sum, s) => sum + s.warn, 0);
  return [
    { text: plural(r.total_rows, 'log row') },
    { text: plural(errors, 'error'), tone: errors ? 'error' : undefined },
    { text: plural(warnings, 'warning'), tone: warnings ? 'warning' : undefined },
    { text: `${plural(r.findings.length, 'problem')} found`, tone: r.findings.length ? 'error' : undefined },
  ];
};

const kubernetesSummary = (r) => [
  { text: plural(r.files_analyzed, 'log file') },
  { text: plural(r.error_lines, 'error line'), tone: r.error_lines ? 'error' : undefined },
  { text: plural(r.warning_lines, 'warning line'), tone: r.warning_lines ? 'warning' : undefined },
  {
    text: `${plural(r.crashed_containers.length, 'crashed container')}`,
    tone: r.crashed_containers.length ? 'error' : undefined,
  },
];

const netshootSummary = (r) => {
  const packets = r.captures.reduce((sum, c) => sum + (c.packet_count || 0), 0);
  return [
    { text: plural(r.captures.length, 'capture') },
    { text: plural(packets, 'packet') },
  ];
};

const umfRtiSummary = (r) => [
  { text: plural(r.counts.topics ?? 0, 'topic') },
  { text: plural(r.total_samples ?? 0, 'sample') },
  { text: plural(r.warnings.length, 'warning'), tone: r.warnings.length ? 'warning' : undefined },
  ...(r.error ? [{ text: 'capture failed', tone: 'error' }] : []),
];

// Renders the AnalysisReport returned by POST /api/analysis/zip or /folder.
// The backend analyzes every tool it finds in the package; each one is a row the
// engineer opens for the full report. Add a tool by giving it an entry in TOOLS
// (id = report field).
const TOOLS = [
  { id: 'axone', label: 'Axone', Component: AxoneReport, summarize: axoneSummary },
  {
    id: 'kubernetes',
    label: 'Kubernetes containers',
    Component: KubernetesReport,
    summarize: kubernetesSummary,
  },
  { id: 'netshoot', label: 'Netshoot network capture', Component: NetshootReport, summarize: netshootSummary },
  { id: 'umf_rti', label: 'UMF RTI', Component: UmfRtiReport, summarize: umfRtiSummary },
];

// Package folders with no analyzer yet, named so the engineer knows they weren't read
const PENDING_LABELS = {
  cms: 'CMS',
  'core-dumps': 'Core dumps',
  firewall: 'Firewall',
  prometheus: 'Prometheus',
};

const AnalysisReport = ({ report, toolFilter }) => {
  const detected = TOOLS.filter(
    (t) =>
      report.tools_detected.includes(t.id) &&
      report[t.id] &&
      (!toolFilter || toolFilter.includes(t.id)),
  );
  const hasDetectedTools = detected.length > 0;
  // With a single tool there is nothing to choose between, so it starts open.
  const [open, setOpen] = useState(
    () => new Set(detected.length === 1 ? [detected[0].id] : []),
  );

  const pending = [
    ...new Set(
      report.skipped_files
        .map((file) => file.split('/')[0])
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
    setOpen((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const allOpen = detected.length > 0 && detected.every((t) => open.has(t.id));

  return (
    <div className="page-stack">
      <section className="card" aria-labelledby="tools-title">
        <div className="tool-rows-head">
          <div>
            <h3 id="tools-title" className="card-title">Tools in this package</h3>
            <p className="card-subtitle">
              {hasDetectedTools
                ? 'Every tool below was analyzed. Click a tool to show or hide its full report.'
                : 'No supported log analyzers were found in this package.'}
              {report.collected_at && ` Collected ${new Date(report.collected_at).toLocaleString()}.`}
            </p>
          </div>
          {detected.length > 1 && (
            <button
              type="button"
              className="link-btn"
              onClick={() => setOpen(new Set(allOpen ? [] : detected.map((t) => t.id)))}
            >
              {allOpen ? 'Collapse all' : 'Expand all'}
            </button>
          )}
        </div>

        <ul className="tool-rows">
          {detected.map(({ id, label, Component, summarize }) => {
            const isOpen = open.has(id);
            const panelId = `tool-report-${id}`;
            return (
              <li key={id} className={`tool-row ${isOpen ? 'open' : ''}`}>
                <h4 className="tool-row-heading">
                  <button
                    type="button"
                    className="tool-row-header"
                    aria-expanded={isOpen}
                    aria-controls={panelId}
                    onClick={() => toggle(id)}
                  >
                    <ChevronRightIcon className="tool-row-chevron" aria-hidden="true" />
                    <span className="tool-row-title">{label}</span>
                    <span className="tool-row-summary">
                      {summarize(report[id]).map((item) => (
                        <span key={item.text} className={item.tone ? `tool-row-stat ${item.tone}` : 'tool-row-stat'}>
                          {item.text}
                        </span>
                      ))}
                    </span>
                  </button>
                </h4>
                {isOpen && (
                  <div id={panelId} className="tool-row-body" role="region" aria-label={`${label} report`}>
                    <Component report={report[id]} />
                  </div>
                )}
              </li>
            );
          })}
          {pending.map((folder) => (
            <li key={folder} className="tool-row pending">
              <div className="tool-row-header" title="Collected, but there is no analyzer for it yet">
                <span className="tool-row-chevron" aria-hidden="true" />
                <span className="tool-row-title">{PENDING_LABELS[folder]}</span>
                <span className="tool-row-summary">
                  <span className="tool-row-stat">Collected · not analyzed yet</span>
                </span>
              </div>
            </li>
          ))}
        </ul>

        {!hasDetectedTools && (
          <div className="alert alert-error log-analysis-empty-error" role="alert">
            <strong>Analysis failed</strong>
            <span>{NO_SUPPORTED_LOGS_MESSAGE}</span>
          </div>
        )}
      </section>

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
