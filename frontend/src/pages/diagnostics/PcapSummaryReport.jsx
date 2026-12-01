import { formatBytes } from './coreDumps';

const formatNumber = (value) => new Intl.NumberFormat().format(Number(value) || 0);

const captureTarget = (capture) => {
  const target = capture.target || {};
  const name = target.name || 'Unknown target';
  return target.namespace ? `${target.namespace}/${name}` : name;
};

const PcapSummaryReport = ({ report }) => {
  const captures = Array.isArray(report?.captures) ? report.captures : [];
  const analyzed = captures.filter(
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
  const unavailable = captures.filter(
    (capture) => capture.tshark_summary && capture.tshark_summary.status !== 'available',
  );

  return (
    <section className="card pcap-summary" aria-labelledby="pcap-summary-title">
      <h3 id="pcap-summary-title" className="card-title">Network capture overview</h3>
      <p className="card-subtitle">
        TShark summaries of the collected PCAPs, including protocol mix, top IP endpoints,
        and selected TCP and DNS indicators.
      </p>

      {captures.length === 0 ? (
        <p className="check-detail">No PCAP captures were included in this package.</p>
      ) : (
        <>
          {analyzed.length > 0 && (
            <>
              <div className="stat-grid pcap-summary-stats" aria-label="PCAP totals">
                <div className="stat-card">
                  <span className="stat-value">{formatNumber(totals.packets)}</span>
                  <span className="stat-label">packets analyzed</span>
                </div>
                <div className="stat-card">
                  <span className="stat-value">{formatBytes(totals.bytes)}</span>
                  <span className="stat-label">captured packet data</span>
                </div>
                <div className="stat-card">
                  <span className="stat-value">{protocolRows.length}</span>
                  <span className="stat-label">protocols observed</span>
                </div>
                <div className="stat-card">
                  <span className="stat-value">{formatNumber(totals.retransmissions)}</span>
                  <span className="stat-label">TCP retransmissions</span>
                </div>
                <div className="stat-card">
                  <span className="stat-value">{formatNumber(totals.resets)}</span>
                  <span className="stat-label">TCP resets</span>
                </div>
                <div className="stat-card">
                  <span className="stat-value">{formatNumber(totals.nxdomain)}</span>
                  <span className="stat-label">DNS NXDOMAIN responses</span>
                </div>
              </div>

              <div className="pcap-summary-grid">
                <section aria-labelledby="pcap-protocols-title">
                  <h4 id="pcap-protocols-title" className="settings-section-title">
                    Protocols
                  </h4>
                  {protocolRows.length === 0 ? (
                    <p className="check-detail">No protocol data found.</p>
                  ) : (
                    <div className="analysis-table-wrap">
                      <table className="analysis-table">
                        <thead>
                          <tr><th>Protocol</th><th>Packets</th><th aria-hidden="true" /></tr>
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

                <section aria-labelledby="pcap-endpoints-title">
                  <h4 id="pcap-endpoints-title" className="settings-section-title">
                    Top IP endpoints
                  </h4>
                  {endpointRows.length === 0 ? (
                    <p className="check-detail">No IP endpoints found.</p>
                  ) : (
                    <div className="analysis-table-wrap">
                      <table className="analysis-table">
                        <thead>
                          <tr><th>Address</th><th>Packet occurrences</th></tr>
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
                    {captureTarget(capture)}: {capture.tshark_summary.message || capture.tshark_summary.status}
                  </span>
                ))}
              </div>
            </details>
          )}

          <section aria-labelledby="pcap-captures-title">
            <h4 id="pcap-captures-title" className="settings-section-title">
              Captures
            </h4>
            <div className="analysis-table-wrap">
              <table className="analysis-table">
                <thead>
                  <tr><th>Target</th><th>Node</th><th>Status</th><th>Packets</th><th>PCAP file</th></tr>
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
    </section>
  );
};

export default PcapSummaryReport;
