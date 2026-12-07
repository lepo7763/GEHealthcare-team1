import {
    EMPTY_CUSTOM_RANGE,
    FUTURE_TIME_ERROR,
    formatRange,
    rangeTimestamps,
} from './timeRange.js';

export const DEFAULT_CMS_PARAMS = {
    range: EMPTY_CUSTOM_RANGE,
};

// The CMS form explicitly asks for UTC.
// Preserve the selected calendar date and clock time as UTC,
// without applying the browser's local timezone.
const parseCmsTime = (value, label) => {
    // Pad 'YYYY-MM-DDTHH:MM' to the full precision the backend expects.
    const timestamp = value.length === 16 ? `${value}:00.000` : value;

    const pattern = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}$/;

    if (!pattern.test(timestamp)) {
        throw new Error(`Enter a valid CMS ${label} date and time in UTC.`);
    }

    // Verify that the calendar date is real, not something like February 30.
    const parsed = new Date(`${timestamp}Z`);

    if (
        !Number.isFinite(parsed.getTime()) ||
        parsed.toISOString() !== `${timestamp}Z`
    ) {
        throw new Error(`Enter a valid CMS ${label} date and time.`);
    }

    return {
        timestamp,
        milliseconds: parsed.getTime(),
    };
};

// Builds the parameters accepted by the backend collection endpoint.
export const toCmsQuery = (value, now = Date.now()) => {
    const range = rangeTimestamps(value.range, { utc: true, now });
    const start = parseCmsTime(range.start, 'start');
    const end = parseCmsTime(range.end, 'end');

    if (Math.max(start.milliseconds, end.milliseconds) > now) {
        throw new Error(FUTURE_TIME_ERROR);
    }

    if (end.milliseconds <= start.milliseconds) {
        throw new Error('CMS end time must be after start time.');
    }

    return new URLSearchParams({
        cms_start_datetime: start.timestamp,
        cms_end_datetime: end.timestamp,
    });
};

export const summarizeCms = (value) =>
    `${formatRange(value.range, { utc: true })} UTC`;