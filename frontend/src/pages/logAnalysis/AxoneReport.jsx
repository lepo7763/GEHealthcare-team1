import { useState } from 'react';

// Axone section of the analysis report (axone/*.csv log exports in the package).
// Descriptions come from the system's logs, so they're only ever rendered as React text
// (which escapes them). Patient IDs were already masked by the backend.

const LEVEL_BADGE = { ERROR: 'badge-error', WARN: 'badge-warning', INFO: 'badge-purple' };
const LEVEL_LABEL = { ERROR: 'Error', WARN: 'Warning', INFO: 'Info' };

// Times are shown in UTC, like the export itself, so they match what engineering sees in the CSV
function formatTime(iso, withDate) {
  if (!iso) return '—';
  const d = new Date(iso);
  const time = d.toISOString().slice(11, 19);
  return withDate ? `${d.toISOString().slice(0, 10)} ${time}` : time;
}

function formatDuration(seconds) {
  if (seconds == null) return '';
  if (seconds < 90) return `${Math.round(seconds)} s`;
  if (seconds < 90 * 60) return `${Math.round(seconds / 60)} min`;
  if (seconds < 36 * 3600) return `${Math.round(seconds / 3600)} h`;
  return `${Math.round(seconds / 86400)} d`;
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

// Stacked error/warning columns per time bucket. Status colors carry meaning here
// (error vs warning), each with a text legend, and every column has a hover tooltip.
const ActivityChart = ({ report, withDate }) => {
  const [hover, setHover] = useState(null);
  const buckets = report.timeline;
  const max = Math.max(1, ...buckets.map((b) => b.error + b.warn));
  const step = formatDuration(report.bucket_seconds);
  const peak = buckets.reduce((best, b) => (b.error + b.warn > best.error + best.warn ? b : best), buckets[0]);

  return (
    <div className="axone-chart-wrap">
      <div className="axone-chart-legend" aria-hidden="true">
        <span><i className="axone-swatch axone-swatch-error" />Errors</span>
        <span><i className="axone-swatch axone-swatch-warning" />Warnings</span>
        <span className="check-detail">per {step} · max {max}</span>
      </div>
      <div
        className="axone-chart"
        role="img"
        aria-label={`Errors and warnings per ${step}. Busiest: ${formatTime(peak.start, withDate)} with ${peak.error} errors and ${peak.warn} warnings.`}
        onMouseLeave={() => setHover(null)}
      >
        {buckets.map((b, i) => (
          <div
            key={b.start}
            className={`axone-chart-col ${hover === i ? 'active' : ''}`}
            onMouseEnter={() => setHover(i)}
          >
            <div className="axone-chart-stack" style={{ height: `${((b.error + b.warn) / max) * 100}%` }}>
              {b.warn > 0 && <div className="axone-seg axone-seg-warning" style={{ flexGrow: b.warn }} />}
              {b.error > 0 && <div className="axone-seg axone-seg-error" style={{ flexGrow: b.error }} />}
            </div>
          </div>
        ))}
        {hover != null && (
          <div
            className="axone-chart-tip"
            style={{ left: `${((hover + 0.5) / buckets.length) * 100}%` }}
            role="presentation"
          >
            <strong>{formatTime(buckets[hover].start, withDate)}</strong>
            <span>{buckets[hover].error} errors</span>
            <span>{buckets[hover].warn} warnings</span>
            <span className="check-detail">{buckets[hover].info} info</span>
          </div>
        )}
      </div>
      <div className="axone-chart-axis check-detail" aria-hidden="true">
        <span>{formatTime(buckets[0].start, withDate)}</span>
        <span>{formatTime(report.end, withDate)} UTC</span>
      </div>
    </div>
  );
};

const AxoneReport = ({ report }) => {
  const start = report.start ? new Date(report.start) : null;
  const end = report.end ? new Date(report.end) : null;
  const withDate = start && end && start.toISOString().slice(0, 10) !== end.toISOString().slice(0, 10);
  const span = start && end ? (end - start) / 1000 : null;
  const errors = report.services.reduce((sum, s) => sum + s.error, 0);
  const warnings = report.services.reduce((sum, s) => sum + s.warn, 0);
  const quiet = report.services.filter((s) => s.went_quiet);

  return (
    <div className="page-stack">
      <section className="stat-grid" aria-label="Axone totals">
        <div className="card stat-card">
          <span className="stat-value">{report.total_rows}</span>
          <span className="stat-label">
            log rows · {formatTime(report.start, withDate)}–{formatTime(report.end, withDate)} UTC
            {span != null && ` (${formatDuration(span)})`}
          </span>
        </div>
        <div className="card stat-card">
          <span className="stat-value analysis-error-text">{errors}</span>
          <span className="stat-label">error rows</span>
        </div>
        <div className="card stat-card">
          <span className="stat-value analysis-warning-text">{warnings}</span>
          <span className="stat-label">warning rows</span>
        </div>
        <div className="card stat-card">
          <span className="stat-value">{report.services.length}</span>
          <span className="stat-label">
            services{quiet.length > 0 && ` · ${quiet.length} went quiet`}
          </span>
        </div>
      </section>

      <section className="card" aria-labelledby="axone-findings-title">
        <h3 id="axone-findings-title" className="card-title">What looks wrong</h3>
        <p className="card-subtitle">
          Known Axone problems found in the export, most likely root cause first.
        </p>
        {report.findings.length === 0 ? (
          <p className="check-detail">No known problems found. Check the issues below for anything unusual.</p>
        ) : (
          <ul className="axone-findings">
            {report.findings.map((f) => (
              <li key={f.id} className={`axone-finding axone-finding-${f.severity}`}>
                <div className="axone-finding-head">
                  <span className={`badge ${f.severity === 'error' ? 'badge-error' : 'badge-warning'}`}>
                    {f.severity === 'error' ? 'Error' : 'Warning'}
                  </span>
                  <strong>{f.title}</strong>
                </div>
                <p className="axone-finding-meta">
                  {plural(f.count, 'line')} · {plural(f.services.length, 'service')}
                  {f.interval_seconds ? ` · repeats every ${formatDuration(f.interval_seconds)}` : ''}
                  {' · '}
                  {formatTime(f.first_seen, withDate)}–{formatTime(f.last_seen, withDate)}
                </p>
                <p className="axone-finding-action">{f.action}</p>
                <p className="check-detail">{f.services.join(', ')}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      {report.timeline.length > 1 && (
        <section className="card" aria-labelledby="axone-activity-title">
          <h3 id="axone-activity-title" className="card-title">Errors and warnings over time</h3>
          <p className="card-subtitle">Bursts point at when something changed. Hover a column for counts.</p>
          <ActivityChart report={report} withDate={withDate} />
        </section>
      )}

      <section className="card" aria-labelledby="axone-issues-title">
        <h3 id="axone-issues-title" className="card-title">Most frequent issues</h3>
        <p className="card-subtitle">
          Warnings and errors, grouped when they differ only by time, IDs or numbers.
        </p>
        {report.issues.length === 0 ? (
          <p className="check-detail">No warnings or errors.</p>
        ) : (
          <div className="analysis-table-wrap">
            <table className="analysis-table">
              <thead>
                <tr><th>Level</th><th>Count</th><th>Example</th><th>Services</th><th>Seen</th><th>Suggested action</th></tr>
              </thead>
              <tbody>
                {report.issues.map((issue) => (
                  <tr key={issue.pattern}>
                    <td><span className={`badge ${LEVEL_BADGE[issue.level]}`}>{LEVEL_LABEL[issue.level]}</span></td>
                    <td className="analysis-num">{issue.count}</td>
                    <td className="axone-example"><code className="mono">{issue.example}</code></td>
                    <td>{issue.services.map((s) => <div key={s}>{s}</div>)}</td>
                    <td className="axone-nowrap">
                      {formatTime(issue.first_seen, withDate)}–{formatTime(issue.last_seen, withDate)}
                      {issue.interval_seconds && (
                        <div className="check-detail">every {formatDuration(issue.interval_seconds)}</div>
                      )}
                    </td>
                    <td className="analysis-action">
                      {issue.recommendation && issue.finding_id ? (
                        // Full action is already in "What looks wrong"; don't repeat it per row
                        <>
                          <strong>{issue.recommendation.title}</strong>
                          <span className="check-detail">See “What looks wrong” above.</span>
                        </>
                      ) : issue.recommendation ? (
                        <>
                          <strong>{issue.recommendation.title}</strong>
                          <span>{issue.recommendation.action}</span>
                        </>
                      ) : (
                        <span className="check-detail">No known fix — send to engineering.</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="axone-services-title">
        <h3 id="axone-services-title" className="card-title">Services</h3>
        <p className="card-subtitle">
          Most errors first. “Went quiet” means the service stopped logging well before the export ended.
        </p>
        <div className="analysis-table-wrap">
          <table className="analysis-table">
            <thead>
              <tr><th>Service</th><th>Errors</th><th>Warnings</th><th>Info</th><th>Last line</th><th>First error</th></tr>
            </thead>
            <tbody>
              {report.services.map((s) => (
                <tr key={`${s.name}-${s.host}`}>
                  <td>
                    <strong>{s.name}</strong>{' '}
                    {s.went_quiet && <span className="badge badge-warning">went quiet</span>}
                    <div className="check-detail mono">{s.host}</div>
                  </td>
                  <td className="analysis-num">{s.error}</td>
                  <td className="analysis-num">{s.warn}</td>
                  <td className="analysis-num">{s.info}</td>
                  <td className="axone-nowrap">{formatTime(s.last_seen, withDate)}</td>
                  <td>{s.first_error ? <code className="mono">{s.first_error}</code> : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="axone-two-col">
        <section className="card" aria-labelledby="axone-health-title">
          <h3 id="axone-health-title" className="card-title">Health checks</h3>
          <p className="card-subtitle">Health-check lines each service logged, and the latest one.</p>
          {report.health_checks.length === 0 ? (
            <p className="check-detail">No health-check lines in this export.</p>
          ) : (
            <ul className="check-list">
              {report.health_checks.map((h) => (
                <li key={h.service}>
                  <div>
                    <span className="check-title">{h.service}</span>
                    <span className="check-detail" style={{ display: 'block' }}>
                      {plural(h.count, 'check')} · last {formatTime(h.last_seen, withDate)} · {h.last_message}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card" aria-labelledby="axone-actions-title">
          <h3 id="axone-actions-title" className="card-title">User actions</h3>
          <p className="card-subtitle">What people did in the Axone UIs during the export.</p>
          {report.user_actions.length === 0 ? (
            <p className="check-detail">No user actions logged.</p>
          ) : (
            <table className="analysis-table">
              <thead>
                <tr><th>Action</th><th>Count</th><th>Last</th></tr>
              </thead>
              <tbody>
                {report.user_actions.map((a) => (
                  <tr key={a.action}>
                    <td>{a.action}</td>
                    <td className="analysis-num">{a.count}</td>
                    <td className="axone-nowrap">{formatTime(a.last_seen, withDate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      <p className="check-detail">
        {plural(report.files_analyzed, 'export file')} analyzed
        {report.skipped_rows > 0 && ` · ${plural(report.skipped_rows, 'row')} could not be parsed`}
        {' · '}Patient IDs are hidden
        {report.patients_mentioned > 0 && ` (${plural(report.patients_mentioned, 'patient')} mentioned)`}.
      </p>
    </div>
  );
};

export default AxoneReport;
