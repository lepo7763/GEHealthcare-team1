import { useCallback, useEffect, useState } from 'react';
import './pages.css';
import './resourceUsage/resourceUsage.css';
import UsageChart from './resourceUsage/UsageChart';
import NamespaceBreakdown from './resourceUsage/NamespaceBreakdown';
import {
  formatBytes,
  formatCores,
  formatDuration,
  formatQuotaValue,
  formatTime,
  percent,
} from './resourceUsage/format';

const POLL_MS = 5000;
const NODE_WARN_PCT = 85;

function usageTone(pct) {
  if (pct === null) return 'purple';
  if (pct >= 95) return 'error';
  if (pct >= NODE_WARN_PCT) return 'warning';
  return 'success';
}

function MeterCard({ label, value, detail, pct, toneLabel }) {
  const tone = usageTone(pct);
  return (
    <div className="card stat-card">
      <span className={`badge badge-${tone}`}>
        {pct === null ? toneLabel : `${pct.toFixed(0)}% ${tone === 'success' ? 'used' : tone === 'warning' ? 'high' : 'critical'}`}
      </span>
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
      {pct !== null && (
        <div className="progress ru-meter" aria-hidden="true">
          <div className={`progress-fill ru-fill-${tone}`} style={{ width: `${Math.min(pct, 100)}%` }} />
        </div>
      )}
      <div className="check-detail">{detail}</div>
    </div>
  );
}

const ResourceUsage = () => {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [resetting, setResetting] = useState(false);

  const load = useCallback(
    (signal) =>
      fetch('/api/resource-usage', { signal })
        .then((res) => {
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          return res.json();
        })
        .then((body) => {
          setData(body);
          setError(null);
        })
        .catch((e) => {
          if (e.name !== 'AbortError') setError(e.message);
        }),
    [],
  );

  useEffect(() => {
    const controller = new AbortController();
    const first = setTimeout(() => load(controller.signal), 0);
    const id = setInterval(() => load(controller.signal), POLL_MS);
    return () => {
      controller.abort();
      clearTimeout(first);
      clearInterval(id);
    };
  }, [load]);

  const reset = async () => {
    setResetting(true);
    try {
      await fetch('/api/resource-usage/reset', { method: 'POST' });
      await load();
    } finally {
      setResetting(false);
    }
  };

  const sampler = data?.sampler;
  const node = data?.nodes?.[0];
  const nodeCpuPct = node ? percent(node.cpu_cores, node.cpu_capacity_cores) : null;
  const nodeMemPct = node ? percent(node.memory_bytes, node.memory_capacity_bytes) : null;
  const quota = Object.fromEntries((data?.quota || []).map((q) => [q.resource, q]));
  const cpuLimit = quota['limits.cpu']?.hard;
  const memLimit = quota['limits.memory']?.hard;
  const appCpuPct = percent(data?.app_now?.cpu_cores, cpuLimit);
  const appMemPct = percent(data?.app_now?.memory_bytes, memLimit);
  const history = data?.history || [];

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div>
          <span className="page-eyebrow">System impact</span>
          <h2 className="page-title">Resource Usage</h2>
          <p className="page-subtitle">
            CPU, memory and network used by this tool&apos;s pods (backend and collection Jobs) while it runs,
            next to the MiniEdge node totals.
          </p>
        </div>
        <div className="ru-actions">
          <a className="btn btn-secondary" href="/api/resource-usage/report.csv">
            Export CSV
          </a>
          <a className="btn btn-secondary" href="/api/resource-usage/report.json">
            Export JSON
          </a>
          <button className="btn btn-primary" onClick={reset} disabled={resetting}>
            {resetting ? 'Resetting…' : 'Reset measurements'}
          </button>
        </div>
      </section>

      {error && (
        <div className="alert alert-error">
          <strong>Could not load resource usage</strong>
          <span>{error}</span>
        </div>
      )}
      {sampler?.last_error && (
        <div className="alert alert-warning">
          <strong>Last sample failed — retrying every {sampler.interval_seconds}s</strong>
          <span className="mono">{sampler.last_error}</span>
        </div>
      )}
      {nodeMemPct !== null && nodeMemPct >= NODE_WARN_PCT && (
        <div className="alert alert-warning">
          <strong>MiniEdge memory is {nodeMemPct.toFixed(0)}% used</strong>
          <span>
            Collection Jobs start with little headroom on this node. Keep captures sequential rather than
            parallel, and check this page while one runs.
          </span>
        </div>
      )}

      <section className="stat-grid">
        <MeterCard
          label="Tool CPU now"
          value={formatCores(data?.app_now?.cpu_cores)}
          pct={appCpuPct}
          toneLabel="no quota"
          detail={`Peak ${formatCores(data?.peaks?.app_cpu_cores)} · limit ${formatCores(cpuLimit)}`}
        />
        <MeterCard
          label="Tool memory now"
          value={formatBytes(data?.app_now?.memory_bytes)}
          pct={appMemPct}
          toneLabel="no quota"
          detail={`Peak ${formatBytes(data?.peaks?.app_memory_bytes)} · limit ${formatBytes(memLimit)}`}
        />
        <MeterCard
          label="Node CPU"
          value={formatCores(node?.cpu_cores)}
          pct={nodeCpuPct}
          toneLabel="—"
          detail={`of ${formatCores(node?.cpu_capacity_cores)} · whole MiniEdge`}
        />
        <MeterCard
          label="Node memory"
          value={formatBytes(node?.memory_bytes)}
          pct={nodeMemPct}
          toneLabel="—"
          detail={`of ${formatBytes(node?.memory_capacity_bytes)} · whole MiniEdge`}
        />
      </section>

      <section className="ru-chart-grid">
        <div className="card">
          <h3 className="card-title">Tool CPU</h3>
          <p className="card-subtitle">Sum of all tool pods, cores</p>
          <UsageChart points={history} valueKey="app_cpu_cores" format={formatCores} ariaLabel="Tool CPU over time" />
        </div>
        <div className="card">
          <h3 className="card-title">Tool memory</h3>
          <p className="card-subtitle">Sum of all tool pods, working set</p>
          <UsageChart
            points={history}
            valueKey="app_memory_bytes"
            format={formatBytes}
            ariaLabel="Tool memory over time"
          />
        </div>
      </section>

      <NamespaceBreakdown namespaces={data?.namespaces} outsidePods={data?.outside_pods} node={node} />

      <section className="card">
        <div className="card-header">
          <div>
            <h3 className="card-title">Per pod</h3>
            <p className="card-subtitle">
              Finished collection Jobs stay listed with their average and peak, so short captures are not lost.
            </p>
          </div>
          <span className="badge badge-purple">{data?.pods?.length ?? 0} pods</span>
        </div>
        <div className="analysis-table-wrap">
          <table className="analysis-table ru-table">
            <thead>
              <tr>
                <th>Component</th>
                <th>Pod</th>
                <th>Status</th>
                <th>Observed</th>
                <th className="analysis-num">CPU avg</th>
                <th className="analysis-num">CPU peak</th>
                <th className="analysis-num">Memory avg</th>
                <th className="analysis-num">Memory peak</th>
                <th className="analysis-num">Net rx / tx</th>
              </tr>
            </thead>
            <tbody>
              {(data?.pods || []).map((p) => (
                <tr key={`${p.namespace}/${p.pod}`}>
                  <td>{p.component}</td>
                  <td className="mono">{p.pod}</td>
                  <td>
                    <span className={`badge ${p.running ? 'badge-success' : 'badge-purple'}`}>
                      {p.running ? 'Running' : 'Finished'}
                    </span>
                  </td>
                  <td>{formatDuration(p.observed_seconds)}</td>
                  <td className="analysis-num">{formatCores(p.cpu_cores_avg)}</td>
                  <td className="analysis-num">{formatCores(p.cpu_cores_peak)}</td>
                  <td className="analysis-num">{formatBytes(p.memory_bytes_avg)}</td>
                  <td className="analysis-num">{formatBytes(p.memory_bytes_peak)}</td>
                  <td className="analysis-num">
                    {formatBytes(p.rx_bytes)} / {formatBytes(p.tx_bytes)}
                  </td>
                </tr>
              ))}
              {data && data.pods.length === 0 && (
                <tr>
                  <td colSpan={9} className="check-detail">
                    No tool pods seen yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="two-col">
        <div className="card">
          <h3 className="card-title">Namespace quota</h3>
          <p className="card-subtitle">What Kubernetes has reserved for the tool, not live usage</p>
          <ul className="check-list">
            {(data?.quota || []).map((q) => {
              const pct = percent(q.used, q.hard);
              return (
                <li key={`${q.quota}/${q.resource}`}>
                  <div className="ru-quota-row">
                    <div className="check-title mono">{q.resource}</div>
                    <div className="check-detail">
                      {formatQuotaValue(q.resource, q.used)} of {formatQuotaValue(q.resource, q.hard)}
                    </div>
                    <div className="progress ru-meter" aria-hidden="true">
                      <div
                        className={`progress-fill ru-fill-${usageTone(pct)}`}
                        style={{ width: `${Math.min(pct ?? 0, 100)}%` }}
                      />
                    </div>
                  </div>
                  <span className="session-time">{pct === null ? '—' : `${pct.toFixed(0)}%`}</span>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="card card-tinted">
          <h3 className="card-title">How this is measured</h3>
          <ul className="ru-notes">
            <li>
              Sampled every {sampler?.interval_seconds ?? 2}s from the kubelet Summary API; metrics-server is not
              available on the MiniEdge. The kubelet refreshes pod stats about every 10s, so neighbouring samples
              can repeat a value.
            </li>
            <li>Memory is the working set, the number the kernel uses for OOM decisions.</li>
            <li>
              Network is the bytes a pod moved while it was observed. Netshoot uses the host network, so the
              kubelet reports 0 B for it.
            </li>
            <li>
              Namespaces: <span className="mono">{(sampler?.namespaces || []).join(', ') || '—'}</span>
            </li>
            <li>
              Measuring since {formatTime(sampler?.started_at)} · last sample {formatTime(sampler?.last_sample)}
            </li>
          </ul>
        </div>
      </section>
    </div>
  );
};

export default ResourceUsage;
