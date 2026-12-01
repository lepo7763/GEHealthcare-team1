import { buildAxoneLogParams } from '../../lib/logExport.js';
import {
  EMPTY_CUSTOM_RANGE,
  FUTURE_TIME_ERROR,
  formatRange,
  rangeTimestamps,
  wallClock,
} from './timeRange.js';

export const DEFAULT_AXONE_PARAMS = {
  scope: 'device',
  deviceuuid: '',
  eventCategory: '',
  range: EMPTY_CUSTOM_RANGE,
};

// Converts the Axone form value into the /api/logs/zip query params. Throws an
// Error with a user-facing message when the parameters are incomplete or invalid.
export const toAxoneQuery = (value, now = Date.now()) => {
  const { start, end } = rangeTimestamps(value.range, { now });
  const params = buildAxoneLogParams({
    scope: value.scope,
    deviceuuid: value.deviceuuid,
    eventCategory: value.eventCategory,
    startTimestamp: start,
    endTimestamp: end,
  });
  const latest = wallClock(now);
  if (['axone_start_timestamp', 'axone_end_timestamp'].some((key) => params.get(key) > latest)) {
    throw new Error(FUTURE_TIME_ERROR);
  }
  return params;
};

// One-line summary for the Review step.
export const summarizeAxone = (value) =>
  [
    value.scope === 'device' ? `One device ${value.deviceuuid.trim() || '(no UUID)'}` : 'All devices',
    formatRange(value.range),
    value.eventCategory.trim() === '' ? 'All events' : `Event category ${value.eventCategory.trim()}`,
    'CSV',
  ].join(' · ');
