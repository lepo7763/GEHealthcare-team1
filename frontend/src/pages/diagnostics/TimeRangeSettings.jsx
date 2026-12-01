import { useState } from 'react';
import { CUSTOM_RANGE, customRangeError, wallClock } from './timeRange';

const WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'];
const pad = (n) => String(n).padStart(2, '0');
const toKey = (y, m, d) => `${y}-${pad(m + 1)}-${pad(d)}`;

// Month grid you click twice on: first click = start date, second = end date.
// With `singleDay`, the first click sets both dates and a second one can still
// change the end date. `onChange`'s second argument is true on a first click.
const RangeCalendar = ({ start, end, today, singleDay, onChange }) => {
  const seed = new Date(`${start || today}T00:00:00`);
  const [view, setView] = useState({ year: seed.getFullYear(), month: seed.getMonth() });
  const { year, month } = view;

  const firstWeekday = new Date(year, month, 1).getDay();
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const cells = [
    ...Array(firstWeekday).fill(null),
    ...Array.from({ length: daysInMonth }, (_, i) => i + 1),
  ];

  const shiftMonth = (delta) => {
    const d = new Date(year, month + delta, 1);
    setView({ year: d.getFullYear(), month: d.getMonth() });
  };

  const pick = (key) => {
    const awaitingEnd = Boolean(start) && (singleDay ? start === end : !end);
    if (!awaitingEnd) onChange({ start: key, end: singleDay ? key : '' }, true); // begin a new range
    else if (key < start) onChange({ start: key, end: start });
    else onChange({ start, end: key });
  };

  const monthLabel = new Date(year, month, 1).toLocaleString(undefined, {
    month: 'long',
    year: 'numeric',
  });

  return (
    <div className="range-calendar" role="group" aria-label="Choose date range">
      <div className="range-calendar-head">
        <button type="button" className="range-calendar-nav" onClick={() => shiftMonth(-1)} aria-label="Previous month">
          ‹
        </button>
        <strong>{monthLabel}</strong>
        <button type="button" className="range-calendar-nav" onClick={() => shiftMonth(1)} aria-label="Next month">
          ›
        </button>
      </div>
      <div className="range-calendar-grid">
        {WEEKDAYS.map((w) => (
          <span key={w} className="range-calendar-weekday">
            {w}
          </span>
        ))}
        {cells.map((day, i) => {
          if (day === null) return <span key={`blank-${i}`} />;
          const key = toKey(year, month, day);
          const isEdge = key === start || key === end;
          const inRange = start && end && key > start && key < end;
          const isFuture = key > today;
          return (
            <button
              key={key}
              type="button"
              className={`range-calendar-day${isEdge ? ' edge' : ''}${inRange ? ' in-range' : ''}`}
              aria-pressed={isEdge}
              disabled={isFuture}
              onClick={() => pick(key)}
            >
              {day}
            </button>
          );
        })}
      </div>
    </div>
  );
};

// Range calendar plus start/end times. `range` has the EMPTY_CUSTOM_RANGE shape.
// With `utc`, "today" and "now" are taken in UTC instead of the browser's time.
// With `singleDayTimes` ({ startTime, endTime }), the first click selects that
// day and fills in those times.
export const DateRangeFields = ({ range, onChange, utc = false, singleDayTimes }) => {
  const bothDates = Boolean(range.start && range.end);
  const patch = (changes) => onChange({ ...range, ...changes });
  const clock = wallClock(undefined, utc);
  const today = clock.slice(0, 10);
  const endIsToday = range.end === today;
  const useNow = endIsToday && range.endNow;
  const zone = utc ? ', UTC' : '';

  return (
    <>
      <RangeCalendar
        start={range.start}
        end={range.end}
        today={today}
        singleDay={Boolean(singleDayTimes)}
        onChange={(dates, isFirstClick) =>
          patch(
            singleDayTimes && isFirstClick
              ? { ...dates, ...singleDayTimes, endNow: false }
              : // Picking today as the end date ticks "Current time" by default.
                { ...dates, endNow: dates.end === today },
          )
        }
      />
      {!bothDates && (
        <small>
          {singleDayTimes
            ? 'Click the start date.'
            : range.start
              ? 'Now click the end date.'
              : 'Click the start date, then the end date.'}
        </small>
      )}
      {singleDayTimes && bothDates && range.start === range.end && (
        <small>To change the end date, click it on the calendar.</small>
      )}
      {bothDates && (
        <div className="form-row">
          <label className="field grow">
            <span>Start time ({range.start}{zone})</span>
            <input
              type="time"
              value={range.startTime}
              onChange={(e) => patch({ startTime: e.target.value })}
            />
          </label>
          <div className="field grow">
            <span>End time ({range.end}{zone})</span>
            <div className="range-end-time">
              <input
                type="time"
                value={range.endTime}
                disabled={useNow}
                max={endIsToday ? clock.slice(11, 16) : undefined}
                onChange={(e) => patch({ endTime: e.target.value })}
              />
              {endIsToday && (
                <label className="range-now-check">
                  <input
                    type="checkbox"
                    checked={useNow}
                    onChange={(e) => patch({ endNow: e.target.checked })}
                  />
                  Current time
                </label>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
};

// Time-window picker: a preset dropdown, or (for "Custom") the date range fields.
// Shared by the services that offer preset windows (Core Dumps, Prometheus).
const TimeRangeSettings = ({
  label,
  hint,
  options,
  sinceHours,
  setSinceHours,
  customRange,
  setCustomRange,
}) => {
  const isCustom = sinceHours === CUSTOM_RANGE;
  const bothDates = Boolean(customRange.start && customRange.end);
  const rangeError = bothDates ? customRangeError(customRange) : '';

  return (
    <>
      <div className="form-row">
        <label className="field grow">
          <span>{label}</span>
          <select value={sinceHours} onChange={(e) => setSinceHours(e.target.value)}>
            {options.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          {hint && <small>{hint}</small>}
        </label>
      </div>

      {isCustom && (
        <>
          <DateRangeFields range={customRange} onChange={setCustomRange} />
          {rangeError && <small className="field-error">{rangeError}</small>}
        </>
      )}
    </>
  );
};

export default TimeRangeSettings;
