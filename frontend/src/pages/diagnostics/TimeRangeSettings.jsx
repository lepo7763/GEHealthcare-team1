import { format } from 'date-fns';
import { Calendar } from '@/components/ui/calendar';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { CUSTOM_RANGE, customRangeError, wallClock } from './timeRange';

// The calendar works with Dates and the form with 'YYYY-MM-DD' keys. Both sides use
// the browser's calendar fields, so a picked day never shifts across time zones.
const toDate = (key) => (key ? new Date(`${key}T00:00:00`) : undefined);
const toKey = (date) => format(date, 'yyyy-MM-dd');

// shadcn calendar you click twice on: first click = start date, second = end date.
// With `singleDay`, the first click sets both dates and a second one can still
// change the end date. `onChange`'s second argument is true on a first click.
const RangeCalendar = ({ start, end, today, singleDay, onChange }) => {
  const todayDate = toDate(today);

  // The calendar's own range logic moves whichever edge is closer once both dates
  // are set; here a third click starts over, so only the clicked day is used.
  const pick = (day) => {
    const key = toKey(day);
    const awaitingEnd = Boolean(start) && (singleDay ? start === end : !end);
    if (!awaitingEnd) onChange({ start: key, end: singleDay ? key : '' }, true); // begin a new range
    else if (key < start) onChange({ start: key, end: start });
    else onChange({ start, end: key });
  };

  return (
    <div role="group" aria-label="Choose date range" className="mt-2 w-fit max-w-full">
      <Calendar
        mode="range"
        selected={start ? { from: toDate(start), to: toDate(end) } : undefined}
        onSelect={(_range, day) => pick(day)}
        defaultMonth={toDate(start) ?? todayDate}
        endMonth={todayDate}
        today={todayDate}
        disabled={{ after: todayDate }}
        captionLayout="dropdown"
        className="rounded-md border border-border shadow-xs"
      />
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
            <Input
              type="time"
              value={range.startTime}
              onChange={(e) => patch({ startTime: e.target.value })}
            />
          </label>
          <div className="field grow">
            <span>End time ({range.end}{zone})</span>
            <div className="range-end-time">
              <Input
                type="time"
                aria-label={`End time (${range.end}${zone})`}
                value={range.endTime}
                disabled={useNow}
                max={endIsToday ? clock.slice(11, 16) : undefined}
                onChange={(e) => patch({ endTime: e.target.value })}
              />
              {endIsToday && (
                <label className="range-now-check">
                  <Checkbox
                    checked={useNow}
                    onCheckedChange={(checked) => patch({ endNow: checked === true })}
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
