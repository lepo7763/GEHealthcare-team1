import { useSyncExternalStore } from 'react';
import { getSettings, subscribeSettings } from './settings';

const useSettings = () => useSyncExternalStore(subscribeSettings, getSettings);

export default useSettings;
