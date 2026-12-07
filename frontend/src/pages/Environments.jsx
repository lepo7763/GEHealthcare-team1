import { useState } from 'react';
import './pages.css';
import './environments.css';

import { getSettings, saveSettings } from '../lib/settings';
import {
  MAX_NAME_LENGTH,
  loadDeviceNames,
  saveDeviceNames,
  withDeviceName,
} from '../lib/deviceNames';

const ICON_PROPS = {
  width: 18,
  height: 18,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 2,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
};

const RoleIcon = ({ role }) => {
  switch (role) {
    case 'gateway':
      return (
        <svg {...ICON_PROPS}>
          <rect x="3" y="14" width="18" height="6" rx="1" />
          <path d="M7 17h.01M11 17h.01M12 14V8M8.5 8.5a5 5 0 0 1 7 0" />
        </svg>
      );
    case 'platform':
    case 'node':
      return (
        <svg {...ICON_PROPS}>
          <rect x="3" y="3" width="18" height="7" rx="1" />
          <rect x="3" y="14" width="18" height="7" rx="1" />
          <path d="M7 6.5h.01M7 17.5h.01" />
        </svg>
      );
    case 'workstation':
      return (
        <svg {...ICON_PROPS}>
          <rect x="3" y="4" width="18" height="12" rx="1" />
          <path d="M8 20h8M12 16v4" />
        </svg>
      );
    default:
      return (
        <svg {...ICON_PROPS}>
          <circle cx="12" cy="12" r="9" />
          <path d="M12 8v4M12 16h.01" />
        </svg>
      );
  }
};

const PencilIcon = () => (
  <svg {...ICON_PROPS} width={14} height={14}>
    <path d="M12 20h9" />
    <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" />
  </svg>
);

const DeviceCard = ({ device, name, renamed, selected, onSelect, onRename }) => {
  const selectable = device.role !== 'gateway';
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');

  const startEdit = () => {
    setDraft(name);
    setEditing(true);
  };
  const finish = (save) => {
    if (save) onRename(device.ip, draft);
    setEditing(false);
  };

  const body = (
    <>
      <span className="env-device-icon"><RoleIcon role={device.role} /></span>
      <span className="env-device-text">
        <span className="env-device-name">{name}</span>
        <span className="env-device-ip mono">{device.ip}</span>
      </span>
    </>
  );

  return (
    <div className={`env-device ${selected ? 'selected' : ''} ${selectable ? 'selectable' : ''}`}>
      {editing ? (
        <>
          <span className="env-device-icon"><RoleIcon role={device.role} /></span>
          <span className="env-device-text">
            <input
              className="env-rename-input"
              value={draft}
              maxLength={MAX_NAME_LENGTH}
              placeholder={device.name}
              aria-label={`Name for ${device.ip}`}
              autoFocus
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') finish(true);
                if (e.key === 'Escape') finish(false);
              }}
              onBlur={() => finish(true)}
            />
            <span className="env-device-ip mono">{device.ip}</span>
          </span>
        </>
      ) : selectable ? (
        <button
          type="button"
          className="env-device-main"
          onClick={() => onSelect(device.ip)}
          aria-pressed={selected}
          title={[device.details, device.mac && `MAC ${device.mac}`, 'Click to use as the platform'].filter(Boolean).join(' · ')}
        >
          {body}
        </button>
      ) : (
        <div className="env-device-main" title={device.mac ? `MAC ${device.mac}` : undefined}>{body}</div>
      )}
      {!editing && (
        <button
          type="button"
          className="env-rename"
          onClick={startEdit}
          title={renamed ? `Rename (detected as ${device.name})` : 'Rename'}
          aria-label={`Rename ${name}`}
        >
          <PencilIcon />
        </button>
      )}
      <span className="env-dot" aria-label="online" />
    </div>
  );
};

const subnetOf = (ip) => ip.split('.').slice(0, 3).join('.');

const Topology = ({ result, selectedIp, onSelect, names, onRename }) => {
  const { network } = result;
  // This PC can be on several networks (e.g. Wi-Fi and the lab switch). One
  // option button per network; the platform's network is chosen first.
  const groups = [];
  for (const device of result.devices) {
    const key = subnetOf(device.ip);
    const group = groups.find((g) => g.key === key);
    if (group) group.devices.push(device);
    else groups.push({ key, devices: [device] });
  }
  const preferred = subnetOf(result.host || selectedIp || network.local_ip || '');
  const [chosen, setChosen] = useState(null);
  const activeKey = groups.some((g) => g.key === chosen)
    ? chosen
    : groups.find((g) => g.key === preferred)?.key ?? groups[0]?.key;
  const devices = groups.find((g) => g.key === activeKey)?.devices ?? [];
  const gateway = devices.find((d) => d.role === 'gateway');
  const others = devices.filter((d) => d.role !== 'gateway');

  return (
    <section className="card" aria-labelledby="env-topology-title">
      <div className="card-header">
        <div>
          <h3 id="env-topology-title" className="card-title">Discovered topology</h3>
          <p className="card-subtitle">
            {devices.length > 0
              ? 'Click the device that is the platform.'
              : network.message}
          </p>
        </div>
        <span className="badge badge-success">
          {devices.length} device{devices.length === 1 ? '' : 's'} online
        </span>
      </div>

      {groups.length > 1 && (
        <div className="env-options" role="radiogroup" aria-label="Network">
          {groups.map((g) => (
            <button
              key={g.key}
              type="button"
              role="radio"
              aria-checked={g.key === activeKey}
              className={`env-option ${g.key === activeKey ? 'active' : ''}`}
              onClick={() => setChosen(g.key)}
            >
              <span className="mono">{g.key}.0/24</span>
              <span className="env-option-count">{g.devices.length}</span>
            </button>
          ))}
        </div>
      )}

      {devices.length > 0 && (
        <div className="env-topology">
          <div className="env-tier">
            {gateway ? (
              <DeviceCard
                device={gateway}
                name={names[gateway.ip] || gateway.name}
                renamed={Boolean(names[gateway.ip])}
                selected={false}
                onSelect={onSelect}
                onRename={onRename}
              />
            ) : (
              <div className="env-device env-device-muted">
                <span className="env-device-text">
                  <span className="env-device-name">Network</span>
                  <span className="env-device-ip mono">{activeKey}.0/24</span>
                </span>
              </div>
            )}
          </div>
          <div className="env-line" aria-hidden="true" />
          <div className="env-tier env-tier-wrap">
            {others.map((device) => (
              <DeviceCard
                key={device.ip}
                device={device}
                name={names[device.ip] || device.name}
                renamed={Boolean(names[device.ip])}
                selected={device.ip === selectedIp}
                onSelect={onSelect}
                onRename={onRename}
              />
            ))}
          </div>
        </div>
      )}
    </section>
  );
};

const CheckRow = ({ title, detail, ok }) => (
  <li>
    <div>
      <div className="check-title">{title}</div>
      <div className="check-detail">{detail}</div>
    </div>
    <span className={`badge ${ok ? 'badge-success' : 'badge-error'}`}>{ok ? 'Passed' : 'Failed'}</span>
  </li>
);

const Environments = ({ onNavigate }) => {
  const [host, setHost] = useState('');
  const [isScanning, setIsScanning] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [selectedIp, setSelectedIp] = useState('');
  const [deviceNames, setDeviceNames] = useState(loadDeviceNames);

  const renameDevice = (ip, name) => {
    const next = withDeviceName(deviceNames, ip, name);
    setDeviceNames(next);
    saveDeviceNames(next);
  };

  const discover = async () => {
    setIsScanning(true);
    setError('');
    setResult(null);
    try {
      const response = await fetch('/api/environments/discover', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ host: host.trim() }),
      });
      if (!response.ok) {
        let detail = `Request failed (${response.status}).`;
        try {
          const body = await response.json();
          if (typeof body?.detail === 'string') detail = body.detail;
          else if (Array.isArray(body?.detail)) detail = body.detail.map((d) => d.msg).join(', ');
        } catch {
          // Non-JSON error body; keep the generic message.
        }
        throw new Error(detail);
      }
      const data = await response.json();
      setResult(data);
      setSelectedIp(data.host || '');
    } catch (err) {
      setError(err.message);
    } finally {
      setIsScanning(false);
    }
  };

  // Saves the address as the Diagnostics host, then opens Diagnostics, which
  // reads it when it loads and shows it already typed in.
  const apply = () => {
    saveSettings({ ...getSettings(), host: selectedIp });
    onNavigate?.('diagnostics');
  };

  const cluster = result?.cluster;

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div>
          <span className="page-eyebrow">Setup</span>
          <h2 className="page-title">Environments</h2>
          <p className="page-subtitle">
            The tool detects the devices this PC is connected to (platform, nodes, workstations)
            and reads the cluster settings, then uses them to configure the analysis tools.
          </p>
        </div>
      </section>

      <section className="card" aria-labelledby="env-connect-title">
        <h3 id="env-connect-title" className="card-title">Platform connection</h3>
        <p className="card-subtitle">
          Cluster details are read with the credentials in <code>~/.kube/config</code> on this machine.
        </p>

        <div className="form-row">
          <label className="field grow">
            <span>Platform IP or hostname</span>
            <input
              value={host}
              placeholder="192.168.0.3"
              disabled={isScanning}
              onChange={(e) => setHost(e.target.value)}
            />
            <small>Optional. Leave empty to detect the platform on the networks this PC is connected to.</small>
          </label>
        </div>

        <div className="action-row">
          <button className="btn btn-primary" onClick={discover} disabled={isScanning}>
            {isScanning && <span className="btn-spinner" aria-hidden="true" />}
            {isScanning ? 'Discovering…' : 'Discover environment'}
          </button>
        </div>

        {isScanning && (
          <div className="progress progress-indeterminate" role="progressbar" aria-label="Discovering environment">
            <div className="progress-fill" />
          </div>
        )}

        {error && (
          <div className="alert alert-error" role="alert">
            <strong>Discovery failed</strong>
            <span>{error}</span>
          </div>
        )}
      </section>

      {result && (
        <>
          <Topology
            result={result}
            selectedIp={selectedIp}
            names={deviceNames}
            onRename={renameDevice}
            onSelect={setSelectedIp}
          />

          <section className="card" aria-labelledby="env-settings-title">
            <h3 id="env-settings-title" className="card-title">Detected settings</h3>
            <ul className="check-list">
              <CheckRow
                title={`Kubernetes ${result.reachability.ok ? 'reachable' : 'unreachable'} (${result.host}:${result.port})`}
                detail={result.reachability.message}
                ok={result.reachability.ok}
              />
              <CheckRow
                title="Cluster authentication"
                detail={result.authentication.message}
                ok={result.authentication.ok}
              />
            </ul>

            {cluster?.ok && (
              <dl className="env-facts">
                <div><dt>Kubernetes version</dt><dd className="mono">{cluster.version}</dd></div>
                <div><dt>Subnet</dt><dd className="mono">{result.network.subnet || '—'}</dd></div>
                <div>
                  <dt>Nodes</dt>
                  <dd>
                    {cluster.nodes.map((n) => (
                      <div key={n.name} className="mono">
                        {n.name} · {n.ip || '—'} · {n.os_image || '—'} · {n.cpu || '?'} CPU · {n.memory || '?'}
                        {n.ready === false ? ' · NotReady' : ''}
                      </div>
                    ))}
                  </dd>
                </div>
                <div>
                  <dt>Namespaces</dt>
                  <dd className="mono">{cluster.namespaces.join(', ') || '—'}</dd>
                </div>
              </dl>
            )}
            {cluster && !cluster.ok && (
              <p className="card-subtitle">Cluster details unavailable: {cluster.message}</p>
            )}

            <div className="action-row">
              <button className="btn btn-primary" onClick={apply} disabled={!selectedIp}>
                {`Use ${selectedIp || 'a device'} for diagnostics`}
              </button>
            </div>
          </section>
        </>
      )}
    </div>
  );
};

export default Environments;
