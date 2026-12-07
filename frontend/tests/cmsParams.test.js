import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
    DEFAULT_CMS_PARAMS,
    toCmsQuery,
    summarizeCms,
} from '../src/pages/diagnostics/cmsParams.js';

const validRange = {
    start: '2026-11-19',
    end: '2026-11-19',
    startTime: '00:00',
    endTime: '00:05',
    endNow: false,
};
const validParams = { range: validRange };
const withRange = (changes) => ({ range: { ...validRange, ...changes } });

test('CMS generates correct API parameters', () => {
    const query = toCmsQuery(validParams);

    assert.equal(
        query.get('cms_start_datetime'),
        '2026-11-19T00:00:00.000'
    );

    assert.equal(
        query.get('cms_end_datetime'),
        '2026-11-19T00:05:00.000'
    );
});

test('CMS rejects missing dates', () => {
    assert.throws(
        () => toCmsQuery(DEFAULT_CMS_PARAMS),
        /valid CMS start/
    );
});

test('CMS rejects equal timestamps', () => {
    assert.throws(
        () => toCmsQuery(withRange({ endTime: '00:00' })),
        /after start/
    );
});

test('CMS rejects reversed timestamps', () => {
    assert.throws(
        () => toCmsQuery(withRange({ end: '2026-11-18', endTime: '23:00' })),
        /after start/
    );
});

test('CMS "current time" is UTC, and future times are rejected', () => {
    const now = Date.parse('2026-11-19T00:03:20.125Z');
    const query = toCmsQuery(withRange({ endNow: true }), now);

    assert.equal(
        query.get('cms_end_datetime'),
        '2026-11-19T00:03:20.125'
    );
    assert.throws(() => toCmsQuery(validParams, now), /future/);
});

test('CMS produces a UTC review summary', () => {
    const summary = summarizeCms(validParams);

    assert.match(summary, /2026-11-19 00:00/);
    assert.match(summary, /UTC/);
});
