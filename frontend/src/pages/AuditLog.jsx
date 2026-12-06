import { Fragment, useEffect, useState } from 'react';
import './pages.css';
import { SERVICES } from './diagnostics/constants';
import { formatBytes } from './diagnostics/coreDumps';

const FILTERS = [
  { id: '', label: 'All events' },
  { id: 'collection', label: 'Collections' },
  { id: 'login', label: 'Sign-ins' },
  { id: 'logout', label: 'Sign-outs' },
];

const EVENT_LABEL = {
  login: 'Signed in',
  logout: 'Signed out',
  collection: 'Diagnostic collection',
};

const STATUS_BADGE = {
  success: 'badge-success',
  failed: 'badge-error',
  cancelled: 'badge-warning',
  rejected: 'badge-warning',
  running: 'badge-purple',
};

const serviceName = (id) => SERVICES.find((s) => s.id === id)?.name || id;

const formatTime = (iso) => (iso ? new Date(iso).toLocaleString() : '—');

const formatDuration = (start, end) => {
  if (!start || !end) return '';
  const seconds = Math.max(0, Math.round((new Date(end) - new Date(start)) / 1000));
  if (seconds < 60) return `${seconds}s`;
  return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
};

const formatValue = (value) => {
  if (value === null || value === undefined || value === '') return 'Not set';
  if (Array.isArray(value)) return value.length ? value.join(', ') : 'Not set';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return String(value);
};

const ParameterDetails = ({ event }) => (
  <div className="audit-details">
    {event.services.map((service) => {
      const params = event.parameters?.[service];
      const entries = params && typeof params === 'object' ? Object.entries(params) : [];
      return (
        <div key={service} className="audit-details-service">
          <div className="check-title">{serviceName(service)}</div>
          {entries.length ? (
            <dl className="summary-list">
              {entries.map(([key, value]) => (
                <div key={key}>
                  <dt className="mono">{key}</dt>
                  <dd>{formatValue(value)}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="check-detail">No parameters.</p>
          )}
        </div>
      );
    })}
    {event.error && (
      <div className={`alert ${event.status === 'success' ? 'alert-warning' : 'alert-error'}`}>
        <strong>{event.status === 'success' ? 'Note' : 'Error'}</strong>
        <span>{event.error}</span>
      </div>
    )}
  </div>
);

const AuditLog = () => {
  const [filter, setFilter] = useState('');
  const [events, setEvents] = useState([]);
  const [status, setStatus] = useState('loading');
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(null);

  // Bumped by the Refresh button to refetch with the same filter.
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const query = filter ? `?type=${filter}` : '';
    fetch(`/api/audit/events${query}`, { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error(`Could not load the audit log (${res.status}).`);
        return res.json();
      })
      .then((data) => {
        setEvents(data);
        setError('');
        setStatus('done');
      })
      .catch((e) => {
        if (e.name === 'AbortError') return;
        setError(e instanceof TypeError
          ? 'Could not reach the backend. Make sure it is running and try again.'
          : e.message);
        setStatus('error');
      });
    return () => controller.abort();
  }, [filter, reloadKey]);

  const reload = (nextFilter = filter) => {
    setStatus('loading');
    setFilter(nextFilter);
    setReloadKey((key) => key + 1);
  };

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div>
          <span className="page-eyebrow">Compliance</span>
          <h2 className="page-title">Audit Log</h2>
          <p className="page-subtitle">
            Every sign-in and diagnostic collection on this workstation: who ran it, which
            tools and parameters were used, and the package it produced.
          </p>
        </div>
      </section>

      <section className="card" aria-labelledby="audit-events-title">
        <div className="card-header">
          <div>
            <h3 id="audit-events-title" className="card-title">Events</h3>
            <p className="card-subtitle">Newest first. Packages are kept for later download.</p>
          </div>
          <span className="badge badge-purple">
            {events.length} event{events.length === 1 ? '' : 's'}
          </span>
        </div>

        <div className="action-row audit-toolbar" role="group" aria-label="Filter events">
          {FILTERS.map((f) => (
            <button
              key={f.id || 'all'}
              type="button"
              className={`btn ${filter === f.id ? 'btn-primary' : 'btn-secondary'}`}
              aria-pressed={filter === f.id}
              onClick={() => reload(f.id)}
            >
              {f.label}
            </button>
          ))}
          <button
            type="button"
            className="btn btn-secondary audit-refresh"
            onClick={() => reload()}
            disabled={status === 'loading'}
          >
            {status === 'loading' ? 'Loading…' : 'Refresh'}
          </button>
        </div>

        {error && (
          <div className="alert alert-error" role="alert">
            <strong>Audit log unavailable</strong>
            <span>{error}</span>
          </div>
        )}

        {status === 'done' && events.length === 0 && (
          <p className="check-detail">No events recorded yet.</p>
        )}

        {events.length > 0 && (
          <div className="analysis-table-wrap">
            <table className="analysis-table audit-table">
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">User</th>
                  <th scope="col">Event</th>
                  <th scope="col">Tools</th>
                  <th scope="col">Status</th>
                  <th scope="col">Package</th>
                </tr>
              </thead>
              <tbody>
                {events.map((event) => {
                  const isCollection = event.type === 'collection';
                  const isOpen = expanded === event.id;
                  return (
                    <Fragment key={event.id}>
                      <tr>
                        <td className="audit-nowrap">
                          {formatTime(event.timestamp)}
                          {isCollection && event.finished_at && (
                            <div className="check-detail">
                              took {formatDuration(event.timestamp, event.finished_at)}
                            </div>
                          )}
                        </td>
                        <td>
                          <div className="check-title">{event.user?.name || event.user?.email}</div>
                          {event.user?.name && (
                            <div className="check-detail mono">{event.user.email}</div>
                          )}
                        </td>
                        <td>{EVENT_LABEL[event.type] || event.type}</td>
                        <td>
                          {isCollection ? (
                            <>
                              <div>{event.services.map(serviceName).join(', ')}</div>
                              <button
                                type="button"
                                className="link-btn"
                                aria-expanded={isOpen}
                                onClick={() => setExpanded(isOpen ? null : event.id)}
                              >
                                {isOpen ? 'Hide parameters' : 'Show parameters'}
                              </button>
                            </>
                          ) : '—'}
                        </td>
                        <td>
                          {isCollection ? (
                            <span className={`badge ${STATUS_BADGE[event.status] || 'badge-purple'}`}>
                              {event.status}
                            </span>
                          ) : '—'}
                        </td>
                        <td>
                          {event.package?.url ? (
                            <a
                              className="btn btn-secondary audit-download"
                              href={event.package.url}
                              download={event.package.filename}
                              title={event.package.filename}
                            >
                              Download ({formatBytes(event.package.size_bytes)})
                            </a>
                          ) : event.package ? (
                            <span className="check-detail">No longer on disk</span>
                          ) : '—'}
                        </td>
                      </tr>
                      {isOpen && (
                        <tr className="audit-details-row">
                          <td colSpan={6}>
                            <ParameterDetails event={event} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
};

export default AuditLog;
