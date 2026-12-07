import { formatBytes, formatCores, percent } from './format';

// Every namespace on the MiniEdge, plus what the node uses outside any pod, so
// it is clear whether this tool or something else is using the system.
export default function NamespaceBreakdown({ namespaces, outsidePods, node }) {
  const memCap = node?.memory_capacity_bytes;
  const cpuCap = node?.cpu_capacity_cores;
  const rows = namespaces || [];

  const shareCell = (value, cap, format) => {
    const pct = percent(value, cap);
    return (
      <td className="ru-share-cell">
        <div className="ru-share">
          <div className="ru-share-track" aria-hidden="true">
            <div className="ru-share-fill" style={{ width: `${Math.min(pct ?? 0, 100)}%` }} />
          </div>
          <span className="analysis-num">{pct === null ? format(value) : `${pct.toFixed(1)}%`}</span>
        </div>
      </td>
    );
  };

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h3 className="card-title">By namespace</h3>
          <p className="card-subtitle">
            All pods on the node, grouped by namespace and sorted by memory. Shares are of the whole MiniEdge.
          </p>
        </div>
        <span className="badge badge-purple">{rows.filter((r) => r.present).length} namespaces</span>
      </div>
      <div className="analysis-table-wrap">
        <table className="analysis-table ru-table">
          <thead>
            <tr>
              <th>Namespace</th>
              <th className="analysis-num">Pods</th>
              <th className="analysis-num">CPU now</th>
              <th className="analysis-num">CPU peak</th>
              <th>CPU share</th>
              <th className="analysis-num">Memory now</th>
              <th className="analysis-num">Memory peak</th>
              <th>Memory share</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.namespace} className={r.present ? undefined : 'ru-row-muted'}>
                <td>
                  <span className="mono">{r.namespace}</span>{' '}
                  {r.ours && <span className="badge badge-purple">this tool</span>}
                  {!r.present && <span className="check-detail"> · no pods now</span>}
                </td>
                <td className="analysis-num">{r.pods}</td>
                <td className="analysis-num">{formatCores(r.cpu_cores_now)}</td>
                <td className="analysis-num">{formatCores(r.cpu_cores_peak)}</td>
                {shareCell(r.cpu_cores_now, cpuCap, formatCores)}
                <td className="analysis-num">{formatBytes(r.memory_bytes_now)}</td>
                <td className="analysis-num">{formatBytes(r.memory_bytes_peak)}</td>
                {shareCell(r.memory_bytes_now, memCap, formatBytes)}
              </tr>
            ))}
            {outsidePods && (
              <tr className="ru-row-outside">
                <td>
                  Outside pods
                  <div className="check-detail">k3s, OS, system services, kernel</div>
                </td>
                <td className="analysis-num">—</td>
                <td className="analysis-num">{formatCores(outsidePods.cpu_cores)}</td>
                <td className="analysis-num">—</td>
                {shareCell(outsidePods.cpu_cores, cpuCap, formatCores)}
                <td className="analysis-num">{formatBytes(outsidePods.memory_bytes)}</td>
                <td className="analysis-num">—</td>
                {shareCell(outsidePods.memory_bytes, memCap, formatBytes)}
              </tr>
            )}
            {rows.length === 0 && (
              <tr>
                <td colSpan={8} className="check-detail">
                  Waiting for the first sample…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
