import { useState } from 'react';
import './pages.css';

import {
  CORE_PRESETS,
  DEFAULT_SETTINGS,
  LOCK_MINUTE_OPTIONS,
  PROM_PRESETS,
  saveSettings,
  validateSettings,
} from '../lib/settings';
import useSettings from '../lib/useSettings';
import { FALLBACK_UMF_DOMAINS, UMF_MIN_DURATION, UMF_MAX_DURATION } from './diagnostics/constants';
import {
  NETSHOOT_SCOPES,
  NETSHOOT_MIN_DURATION,
  NETSHOOT_MAX_DURATION,
} from './diagnostics/netshootSettings';

const SelectField = ({ label, error, value, onChange, options }) => (
  <label className="field grow">
    <span>{label}</span>
    <select value={value} onChange={(e) => onChange(e.target.value)} aria-invalid={Boolean(error)}>
      {options.map((option) => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
    </select>
    {error && <small className="field-error">{error}</small>}
  </label>
);

const DurationField = ({ label, min, max, error, value, onChange }) => (
  <label className="field grow">
    <span>{label}</span>
    <input
      type="number"
      min={min}
      max={max}
      step="1"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-invalid={Boolean(error)}
    />
    <small>Between {min} and {max} seconds.</small>
    {error && <small className="field-error">{error}</small>}
  </label>
);

const Settings = () => {
  const saved = useSettings();
  const [draft, setDraft] = useState(saved);
  // null, or { ok, text } after Save / Reset.
  const [notice, setNotice] = useState(null);

  const errors = validateSettings(draft);
  const isValid = Object.keys(errors).length === 0;
  const isDirty = Object.keys(DEFAULT_SETTINGS).some((key) => draft[key] !== saved[key]);

  const update = (key) => (value) => {
    setDraft((previous) => ({ ...previous, [key]: value }));
    setNotice(null);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!isValid) return;
    const stored = saveSettings(draft);
    setDraft({ ...draft, host: draft.host.trim() });
    setNotice(
      stored
        ? { ok: true, text: 'Settings saved.' }
        : {
            ok: false,
            text: 'This browser could not store the settings. They apply only until the page is reloaded.',
          },
    );
  };

  // Only fills the form; nothing changes until Save changes is clicked.
  const handleReset = () => {
    setDraft({ ...DEFAULT_SETTINGS });
    const differs = Object.keys(DEFAULT_SETTINGS).some((key) => DEFAULT_SETTINGS[key] !== saved[key]);
    setNotice(
      differs
        ? { ok: false, text: 'Defaults restored in the form. Click Save changes to apply them.' }
        : { ok: true, text: 'Your saved settings are already the defaults.' },
    );
  };

  return (
    <form className="page-stack" onSubmit={handleSubmit} noValidate>
      <section className="page-hero">
        <div>
          <span className="page-eyebrow">Workstation preferences</span>
          <h2 className="page-title">Settings</h2>
          <p className="page-subtitle">
            Saved in this browser only. Anyone using this browser can change them.
          </p>
        </div>
      </section>

      <section className="card" aria-labelledby="settings-security-title">
        <h3 id="settings-security-title" className="card-title">Security</h3>
        <p className="card-subtitle">
          The session locks after a period of inactivity. Running collections keep going.
        </p>
        <div className="form-row">
          <SelectField
            label="Auto-lock after"
            error={errors.lockMinutes}
            value={draft.lockMinutes}
            onChange={(value) => update('lockMinutes')(Number(value))}
            options={LOCK_MINUTE_OPTIONS.map((minutes) => ({
              value: minutes,
              label: `${minutes} ${minutes === 1 ? 'minute' : 'minutes'} of inactivity`,
            }))}
          />
        </div>
      </section>

      <section className="card" aria-labelledby="settings-connection-title">
        <h3 id="settings-connection-title" className="card-title">Connection</h3>
        <p className="card-subtitle">Prefills the Connect step in Diagnostics.</p>
        <div className="form-row">
          <label className="field grow">
            <span>Default platform IP or hostname</span>
            <input
              value={draft.host}
              placeholder="192.168.0.3"
              onChange={(e) => update('host')(e.target.value)}
              aria-invalid={Boolean(errors.host)}
            />
            <small>Leave blank to start with an empty field.</small>
            {errors.host && <small className="field-error">{errors.host}</small>}
          </label>
        </div>
      </section>

      <section className="card" aria-labelledby="settings-collection-title">
        <h3 id="settings-collection-title" className="card-title">Collection defaults</h3>
        <p className="card-subtitle">
          Starting values for the Diagnostics page. You can still change them for each session.
        </p>

        <h4 className="check-title">Netshoot Network Capture</h4>
        <div className="form-row">
          <SelectField
            label="Capture scope"
            error={errors.netshootScope}
            value={draft.netshootScope}
            onChange={update('netshootScope')}
            options={NETSHOOT_SCOPES}
          />
          <DurationField
            label="Capture duration (seconds)"
            min={NETSHOOT_MIN_DURATION}
            max={NETSHOOT_MAX_DURATION}
            error={errors.netshootDuration}
            value={draft.netshootDuration}
            onChange={update('netshootDuration')}
          />
        </div>

        <h4 className="check-title">UMF RTI</h4>
        <div className="form-row">
          <SelectField
            label="Domain"
            error={errors.umfDomain}
            value={draft.umfDomain}
            onChange={(value) => update('umfDomain')(Number(value))}
            options={FALLBACK_UMF_DOMAINS.map((option) => ({
              value: option.domain,
              label: `${option.domain} · ${option.label}`,
            }))}
          />
          <DurationField
            label="Capture duration (seconds)"
            min={UMF_MIN_DURATION}
            max={UMF_MAX_DURATION}
            error={errors.umfDuration}
            value={draft.umfDuration}
            onChange={update('umfDuration')}
          />
        </div>

        <div className="form-row">
          <SelectField
            label="Prometheus data from"
            error={errors.promSince}
            value={draft.promSince}
            onChange={update('promSince')}
            options={PROM_PRESETS}
          />
          {/* Empty column: keeps this box the same width as Capture scope. */}
          <div className="field grow" aria-hidden="true" />
        </div>
        <div className="form-row">
          <SelectField
            label="Core dumps since"
            error={errors.coreSince}
            value={draft.coreSince}
            onChange={update('coreSince')}
            options={CORE_PRESETS}
          />
          <div className="field grow" aria-hidden="true" />
        </div>
      </section>

      {notice && (
        <div className={`alert ${notice.ok ? 'alert-success' : 'alert-warning'}`} role="status">
          <strong>{notice.text}</strong>
        </div>
      )}

      <div className="action-row">
        <button
          type="button"
          className="btn btn-secondary"
          onClick={handleReset}
        >
          Reset to defaults
        </button>
        <button type="submit" className="btn btn-primary" disabled={!isDirty || !isValid}>
          Save changes
        </button>
      </div>
    </form>
  );
};

export default Settings;
