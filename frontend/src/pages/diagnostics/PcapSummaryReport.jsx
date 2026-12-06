import { formatBytes } from './coreDumps';

const formatNumber = (value) => new Intl.NumberFormat().format(Number(value) || 0);

const captureTarget = (capture) => {
  const target = capture.target || {};
  const name = target.name || 'Unknown target';
  return target.namespace ? `${target.namespace}/${name}` : name;
};

const PcapSummaryReport = ({ report }) => {
  const captures = Array.isArray(report?.captures) ? report.captures : [];
  const pcapFiles = captures.filter((capture) => capture.pcap_file);
  const analyzed = pcapFiles.filter(
    (capture) => capture.tshark_summary?.status === 'available',
  );
  const totals = analyzed.reduce(
    (result, capture) => {
      const summary = capture.tshark_summary;
      result.packets += Number(summary.packet_count) || 0;
      result.bytes += Number(summary.total_bytes) || 0;
      result.retransmissions += Number(summary.tcp_retransmissions) || 0;
      result.resets += Number(summary.tcp_resets) || 0;
      result.nxdomain += Number(summary.dns_nxdomain) || 0;
      return result;
    },
    { packets: 0, bytes: 0, retransmissions: 0, resets: 0, nxdomain: 0 },
  );

  const protocols = new Map();
  const endpoints = new Map();
  analyzed.forEach((capture) => {
    capture.tshark_summary.protocols?.forEach(({ name, packets }) => {
      protocols.set(name, (protocols.get(name) || 0) + (Number(packets) || 0));
    });
    capture.tshark_summary.top_endpoints?.forEach(({ address, packets }) => {
      endpoints.set(address, (endpoints.get(address) || 0) + (Number(packets) || 0));
    });
  });

  const protocolRows = [...protocols.entries()].sort((a, b) => b[1] - a[1]);
  const endpointRows = [...endpoints.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 10);
  const maxProtocolCount = Math.max(1, ...protocolRows.map(([, count]) => count));
  const unavailable = pcapFiles.filter(
    (capture) => capture.tshark_summary?.status !== 'available',
  );
  const conclusion = pcapFiles.length === 0
    ? 'No PCAP files were included, so no network conclusion is available.'
    : analyzed.length === 0
      ? `No TShark summaries were available for the ${pcapFiles.length} PCAP files.`
      : [
        `${analyzed.length} of ${pcapFiles.length} PCAP files were summarized, covering ${formatNumber(totals.packets)} packets.`,
        totals.resets || totals.retransmissions
          ? `The summaries reported ${formatNumber(totals.resets)} TCP resets and ${formatNumber(totals.retransmissions)} retransmissions.`
          : 'No TCP resets or retransmissions were reported in the summarized captures.',
        totals.nxdomain
          ? `The summaries reported ${formatNumber(totals.nxdomain)} DNS NXDOMAIN responses.`
          : 'No DNS NXDOMAIN responses were reported in the summarized captures.',
      ].join(' ');
  return (
    <div className="page-stack pcap-summary" aria-labelledby="pcap-summary-title">
      <section className="card">
        <div className="card-header">
          <div>
            <h3 id="pcap-summary-title" className="card-title">Network capture overview</h3>
            <p className="card-subtitle" style={{ marginBottom: 0 }}>
              TShark summaries of the collected PCAPs, including protocol mix, top IP endpoints,
              and selected TCP and DNS indicators.
            </p>
          </div>
        </div>
      </section>

      {captures.length === 0 ? (
        <section className="card">
          <p className="check-detail" style={{ margin: 0 }}>
            No PCAP files were included in this package.
          </p>
        </section>
      ) : (
        <>
          {analyzed.length > 0 && (
            <>
              <section className="stat-grid" aria-label="PCAP totals">
                <div className="card stat-card">
                  <span className="badge badge-purple">
                    {analyzed.length} {analyzed.length === 1 ? 'capture' : 'captures'}
                  </span>
                  <div className="stat-value">{formatNumber(totals.packets)}</div>
                  <div className="stat-label">packets · {formatBytes(totals.bytes)}</div>
                </div>

                <div className="card stat-card">
                  <span className="badge badge-purple">
                    {protocolRows[0] ? `Top: ${protocolRows[0][0]}` : 'No protocols'}
                  </span>
                  <div className="stat-value">{protocolRows.length}</div>
                  <div className="stat-label">
                    protocols · {endpointRows.length} top {endpointRows.length === 1 ? 'endpoint' : 'endpoints'}
                  </div>
                </div>

                <div className="card stat-card">
                  <span className={`badge ${totals.resets > 0 ? 'badge-error' : totals.retransmissions > 0 ? 'badge-warning' : 'badge-success'}`}>
                    {formatNumber(totals.resets)} TCP {totals.resets === 1 ? 'reset' : 'resets'}
                  </span>
                  <div className={`stat-value ${totals.retransmissions > 0 ? 'analysis-warning-text' : ''}`}>
                    {formatNumber(totals.retransmissions)}
                  </div>
                  <div className="stat-label">TCP retransmissions</div>
                </div>

                <div className="card stat-card">
                  <span className={`badge ${totals.nxdomain > 0 ? 'badge-warning' : 'badge-success'}`}>
                    {totals.nxdomain > 0 ? 'Attention' : 'Healthy'}
                  </span>
                  <div className={`stat-value ${totals.nxdomain > 0 ? 'analysis-warning-text' : ''}`}>
                    {formatNumber(totals.nxdomain)}
                  </div>
                  <div className="stat-label">DNS NXDOMAIN responses</div>
                </div>
              </section>

              <div className="pcap-summary-grid">
                <section className="card" aria-labelledby="pcap-protocols-title">
                  <h3 id="pcap-protocols-title" className="card-title">Protocols</h3>
                  <p className="card-subtitle">Packets observed across captured traffic.</p>
                  {protocolRows.length === 0 ? (
                    <p className="check-detail">No protocol data found.</p>
                  ) : (
                    <div className="analysis-table-wrap">
                      <table className="analysis-table">
                        <thead>
                          <tr><th>Protocol</th><th className="analysis-num">Packets</th><th aria-hidden="true" /></tr>
                        </thead>
                        <tbody>
                          {protocolRows.map(([name, count]) => (
                            <tr key={name}>
                              <td>{name}</td>
                              <td className="analysis-num">{formatNumber(count)}</td>
                              <td className="analysis-bar-cell">
                                <div
                                  className="analysis-bar pcap-protocol-bar"
                                  style={{ width: `${(count / maxProtocolCount) * 100}%` }}
                                />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>

                <section className="card" aria-labelledby="pcap-endpoints-title">
                  <h3 id="pcap-endpoints-title" className="card-title">Top IP endpoints</h3>
                  <p className="card-subtitle">Most active addresses by packet occurrences.</p>
                  {endpointRows.length === 0 ? (
                    <p className="check-detail">No IP endpoints found.</p>
                  ) : (
                    <div className="analysis-table-wrap">
                      <table className="analysis-table">
                        <thead>
                          <tr><th>Address</th><th className="analysis-num">Packet occurrences</th></tr>
                        </thead>
                        <tbody>
                          {endpointRows.map(([address, count]) => (
                            <tr key={address}>
                              <td><code className="mono">{address}</code></td>
                              <td className="analysis-num">{formatNumber(count)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>
              </div>
            </>
          )}

          {unavailable.length > 0 && (
            <details className="alert alert-warning pcap-summary-unavailable" role="status">
              <summary>No TShark summary is available for these captures</summary>
              <div>
                <strong>Some PCAPs could not be summarized</strong>
                {unavailable.map((capture) => (
                  <span className="pcap-summary-message" key={`${capture.node}-${capture.pcap_file}`}>
                    {captureTarget(capture)}: {capture.tshark_summary?.message
                      || capture.tshark_summary?.status
                      || 'No TShark summary was generated.'}
                  </span>
                ))}
              </div>
            </details>
          )}

          <section className="card" aria-labelledby="pcap-captures-title">
            <h3 id="pcap-captures-title" className="card-title">Captures</h3>
            <p className="card-subtitle">Per-target capture status and generated PCAP files.</p>
            <div className="analysis-table-wrap">
              <table className="analysis-table">
                <thead>
                  <tr><th>Target</th><th>Node</th><th>Status</th><th className="analysis-num">Packets</th><th>PCAP file</th></tr>
                </thead>
                <tbody>
                  {captures.map((capture) => (
                    <tr key={`${capture.node}-${capture.pcap_file || captureTarget(capture)}`}>
                      <td><code className="mono">{captureTarget(capture)}</code></td>
                      <td><code className="mono">{capture.node}</code></td>
                      <td>
                        <span className={`badge ${capture.pcap_status === 'captured' ? 'badge-success' : 'badge-warning'}`}>
                          {capture.pcap_status}
                        </span>
                      </td>
                      <td className="analysis-num">{formatNumber(capture.packet_count)}</td>
                      <td><code className="mono">{capture.pcap_file || '—'}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      <section className="card" aria-labelledby="pcap-conclusion-title">
        <h3 id="pcap-conclusion-title" className="card-title">Conclusion</h3>
        <p className="check-detail" style={{ marginBottom: 0 }}>{conclusion}</p>
      </section>
    </div>
  );
};

export default PcapSummaryReport;
