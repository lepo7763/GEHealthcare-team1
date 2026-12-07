import { DateRangeFields } from './TimeRangeSettings';

const CmsSettings = ({ value, onChange, issue }) => {
    const set = (patch) => onChange({ ...value, ...patch });

    return (
        <div
            className="log-export-fields log-export-form"
            aria-describedby="cms-time-hint"
        >
            <DateRangeFields
                range={value.range}
                onChange={(range) => set({ range })}
                utc
            />

            <p id="cms-time-hint" className="log-export-hint">
                Select a UTC time range for the CMS snapshot.
                The end time must be after the start time.
            </p>

            <p className="log-export-hint">
                CMS generates a snapshot archive for the selected period.
                The archive will be included in the diagnostic ZIP.
            </p>

            {issue && (
                <small className="field-error" role="status">
                    {issue}
                </small>
            )}
        </div>
    );
};

export default CmsSettings;