import { DownloadIcon } from 'lucide-react';

const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`;

const listOrDash = (items) => (items && items.length > 0 ? items.join(', ') : '—');

function conclusionFor(report) {
  const counts = report.counts || {};
  if (report.error) return 'The UMF RTI capture failed, so there are no results to review.';
  if (!report.has_discovery) {
    return 'The capture ran, but no discovery data was recorded, so the topics could not be listed.';
  }
  const topicsText = `${plural(counts.topics ?? 0, 'topic')} discovered on domain ${report.domain_id ?? '?'}`;
  if ((report.total_samples ?? 0) === 0) {
    return `${topicsText}, but no samples were recorded. The source may have been idle during the capture.`;
  }
  const sampleText = `${plural(report.total_samples, 'sample')} recorded across ${plural(counts.topics_with_samples ?? 0, 'topic')}`;
  return report.warnings?.length > 0
    ? `${topicsText}; ${sampleText}. Review the warnings above.`
    : `${topicsText}; ${sampleText}. No problems were reported.`;
}

const UmfRtiReport = ({ report, packageId }) => {
  const counts = report?.counts || {};
  const topics = Array.isArray(report?.topics) ? report.topics : [];
  const warnings = Array.isArray(report?.warnings) ? report.warnings : [];
  const participant = report?.participants?.[0];
  const hasSamples = (report?.total_samples ?? 0) > 0;
  // Saved packages are downloaded from the backend; uploads carry the XML in the report
  let xmlHref = null;
  if (report.has_discovery_xml && packageId) {
    xmlHref = `/api/logs/packages/${encodeURIComponent(packageId)}/umf-rti/discovery.xml`;
  } else if (report.discovery_xml) {
    xmlHref = `data:application/xml;charset=utf-8,${encodeURIComponent(report.discovery_xml)}`;
  }

  return (
    <div className="page-stack">
      <section className="card" aria-labelledby="umf-rti-report-title">
        <div className="tool-rows-head">
          <div>
            <h3 id="umf-rti-report-title" className="card-title">UMF RTI capture</h3>
            <p className="card-subtitle">
              What the capture saw on the bus: who is publishing and subscribing, and how much data came through.
              Recorded sample values are not shown.
            </p>
          </div>
          {xmlHref && (
            <a
              className="btn btn-secondary"
              href={xmlHref}
              download="discovery.xml"
            >
              <DownloadIcon aria-hidden="true" /> Download discovery.xml
            </a>
          )}
        </div>
      </section>

      {report.error && (
        <div className="alert alert-error" role="alert">
          <strong>UMF RTI capture failed</strong>
          <span>{report.error}</span>
        </div>
      )}

      {warnings.map((warning) => (
        <div key={warning} className="alert alert-warning" role="status">
          <strong>Warning</strong>
          <span>{warning}</span>
        </div>
      ))}

      <section className="stat-grid" aria-label="UMF RTI summary">
        <div className="card stat-card">
          <span className={`badge ${hasSamples ? 'badge-success' : 'badge-warning'}`}>
            {hasSamples ? 'Data received' : 'No samples'}
          </span>
          <div className={`stat-value ${hasSamples ? '' : 'analysis-warning-text'}`}>
            {(report.total_samples ?? 0).toLocaleString()}
          </div>
          <div className="stat-label">
            samples · {plural(counts.topics_with_samples ?? 0, 'topic')} with data
          </div>
        </div>

        <div className="card stat-card">
          <span className="badge badge-purple">Domain {report.domain_id ?? '—'}</span>
          <div className="stat-value">{report.duration_seconds ?? '—'}</div>
          <div className="stat-label">
            seconds recorded · {plural((report.recording_files || []).length, 'recording file')}
          </div>
        </div>

        <div className="card stat-card">
          <span className="badge badge-purple">
            {participant ? participant.product_version || 'Participant' : 'No participant'}
          </span>
          <div className="stat-value">{counts.participants ?? 0}</div>
          <div className="stat-label">
            {counts.participants === 1 ? 'participant' : 'participants'} ·{' '}
            {plural(counts.writers ?? 0, 'writer')} · {plural(counts.readers ?? 0, 'reader')}
          </div>
        </div>

        <div className="card stat-card">
          <span className="badge badge-purple">Discovery</span>
          <div className="stat-value">{counts.topics ?? 0}</div>
          <div className="stat-label">topics discovered</div>
        </div>
      </section>

      <section className="card" aria-labelledby="umf-rti-topics-title">
        <h3 id="umf-rti-topics-title" className="card-title">Topics</h3>
        <p className="card-subtitle">
          Each topic the router publishes or subscribes to, with its QoS and the samples recorded.
        </p>
        {topics.length === 0 ? (
          <p className="check-detail">No topics were discovered.</p>
        ) : (
          <div className="analysis-table-wrap">
            <table className="analysis-table">
              <thead>
                <tr>
                  <th>Topic</th>
                  <th>Type</th>
                  <th className="analysis-num">Writers</th>
                  <th className="analysis-num">Readers</th>
                  <th>Reliability</th>
                  <th>Durability</th>
                  <th>Partitions</th>
                  <th className="analysis-num">Samples</th>
                </tr>
              </thead>
              <tbody>
                {topics.map((topic) => (
                  <tr key={topic.topic}>
                    <td><code className="mono">{topic.topic}</code></td>
                    <td><code className="mono">{topic.type}</code></td>
                    <td className="analysis-num">{topic.writers}</td>
                    <td className="analysis-num">{topic.readers}</td>
                    <td>{listOrDash(topic.reliability)}</td>
                    <td>{listOrDash(topic.durability)}</td>
                    <td>{listOrDash(topic.partitions)}</td>
                    <td className="analysis-num">
                      {topic.samples > 0 ? (
                        <span className="badge badge-success">{topic.samples.toLocaleString()}</span>
                      ) : (
                        '0'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="umf-rti-conclusion-title">
        <h3 id="umf-rti-conclusion-title" className="card-title">Conclusion</h3>
        <p className="check-detail" style={{ marginBottom: 0 }}>{conclusionFor(report)}</p>
      </section>
    </div>
  );
};

export default UmfRtiReport;
