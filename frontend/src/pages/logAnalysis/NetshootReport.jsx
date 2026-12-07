import { useState } from 'react';
import { ChevronRightIcon } from 'lucide-react';

const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`;

const captureTarget = (capture) => {
  const target = capture.target || {};
  const name = target.name || 'Unknown target';
  return target.namespace ? `${target.namespace}/${name}` : name;
};

const NetshootReport = ({ report }) => {
  const [isOpen, setIsOpen] = useState(true);
  const captures = Array.isArray(report?.captures) ? report.captures : [];
  const pcapFiles = captures.filter((capture) => capture.pcap_file);
  const emptyFiles = pcapFiles.filter(
    (capture) =>
      capture.pcap_status === 'empty'
      || (capture.packet_count != null && Number(capture.packet_count) === 0),
  );
  const panelId = 'netshoot-report-details';
  const conclusion = pcapFiles.length === 0
    ? 'No PCAP files were included in this package.'
    : emptyFiles.length > 0
      ? `${pcapFiles.length} PCAP ${pcapFiles.length === 1 ? 'file is' : 'files are'} listed; ${emptyFiles.length} captured zero packets.`
      : `${pcapFiles.length} PCAP ${pcapFiles.length === 1 ? 'file is' : 'files are'} listed, and all captured packets.`;

  return (
    <div className="page-stack">
      <section className="card" aria-labelledby="netshoot-report-title">
        <div className="tool-rows-head">
          <div>
            <h3 id="netshoot-report-title" className="card-title">Netshoot network capture</h3>
            <p className="card-subtitle">
              Review the PCAP files included in this package, including captures with zero packets.
            </p>
          </div>
        </div>
        <ul className="tool-rows">
          <li className={`tool-row ${isOpen ? 'open' : ''}`}>
            <h4 className="tool-row-heading">
              <button
                type="button"
                className="tool-row-header"
                aria-expanded={isOpen}
                aria-controls={panelId}
                onClick={() => setIsOpen((open) => !open)}
              >
                <ChevronRightIcon className="tool-row-chevron" aria-hidden="true" />
                <span className="tool-row-title">Network analysis</span>
                <span className="tool-row-summary">
                  <span className="tool-row-stat">{plural(pcapFiles.length, 'PCAP file')}</span>
                </span>
              </button>
            </h4>
            {isOpen && (
              <div id={panelId} className="tool-row-body" role="region" aria-label="Netshoot report">
                <div className="page-stack">
                  <section className="card" aria-labelledby="netshoot-pcaps-title">
                    <h3 id="netshoot-pcaps-title" className="card-title">PCAP files</h3>
                    {pcapFiles.length === 0 ? (
                      <p className="check-detail">No PCAP files were included in this package.</p>
                    ) : (
                      <div className="analysis-table-wrap">
                        <table className="analysis-table">
                          <thead>
                            <tr>
                              <th>Target</th>
                              <th>Node</th>
                              <th>Status</th>
                              <th className="analysis-num">Packets</th>
                              <th>PCAP file</th>
                            </tr>
                          </thead>
                          <tbody>
                            {pcapFiles.map((capture) => (
                              <tr key={`${capture.node}-${capture.pcap_file}`}>
                                <td>{captureTarget(capture)}</td>
                                <td><code className="mono">{capture.node}</code></td>
                                <td>
                                  <span className={`badge ${capture.pcap_status === 'captured' ? 'badge-success' : 'badge-warning'}`}>
                                    {capture.pcap_status}
                                  </span>
                                </td>
                                <td className="analysis-num">{capture.packet_count ?? '—'}</td>
                                <td><code className="mono">{capture.pcap_file}</code></td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </section>
                  <section className="card" aria-labelledby="netshoot-conclusion-title">
                    <h3 id="netshoot-conclusion-title" className="card-title">Conclusion</h3>
                    <p className="check-detail" style={{ marginBottom: 0 }}>{conclusion}</p>
                  </section>
                </div>
              </div>
            )}
          </li>
        </ul>
      </section>
    </div>
  );
};

export default NetshootReport;
