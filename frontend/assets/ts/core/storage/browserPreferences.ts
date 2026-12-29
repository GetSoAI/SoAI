/* SoAI - Account-scoped browser capabilities [frontend/assets/ts/core/storage/browserPreferences.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getWindow } from '@core/environment/public.ts';
import { createAbortError } from '@core/errors/abort.ts';
import { ChangeNotificationSource } from '@core/primitives/changeNotificationSource.ts';
import { preferenceRequestIdentityIsCurrent, readPreferenceRequestIdentity } from '@core/storage/chatpreferences/preferenceRequestIdentity.ts';
import type { StorageRuntime } from '@core/storage/service/types.ts';

type BrowserPreference = 'desktopNotificationsEnabled' | 'keepScreenAwakeEnabled';
const disabled = { desktopNotificationsEnabled: false, keepScreenAwakeEnabled: false };

const createBrowserPreferences = (runtime: StorageRuntime) => {
    const changes = new ChangeNotificationSource();
    let values = disabled;
    let active: { current: () => boolean; keys: Record<BrowserPreference, string> } | null = null;

    const refresh = (): void => {
        const session = active;
        if (!session?.current()) return;
        const read = (key: string): boolean => {
            const result = runtime.readOptionalRecord('localStorage', key, 5);
            return result.type === 'value' && result.value === true;
        };
        const desktopNotificationsEnabled = read(session.keys.desktopNotificationsEnabled);
        const keepScreenAwakeEnabled = read(session.keys.keepScreenAwakeEnabled);
        if (!session.current() || (values.desktopNotificationsEnabled === desktopNotificationsEnabled && values.keepScreenAwakeEnabled === keepScreenAwakeEnabled)) return;
        values = { desktopNotificationsEnabled, keepScreenAwakeEnabled };
        changes.notify();
    };

    const initialize = (signal: AbortSignal): void => {
        const identity = readPreferenceRequestIdentity(runtime.state);
        if (!identity || signal.aborted || !preferenceRequestIdentityIsCurrent(runtime.state, identity)) return;
        const keys = {
            desktopNotificationsEnabled: `soai.ui.desktopNotifications.v1.${identity.userId}`,
            keepScreenAwakeEnabled: `soai.ui.keepScreenAwake.v1.${identity.userId}`
        };
        const current = (): boolean => !signal.aborted && preferenceRequestIdentityIsCurrent(runtime.state, identity);
        active = { current, keys };
        const browser = getWindow();
        browser.addEventListener(
            'storage',
            (event) => {
                if (event.key === null || event.key === keys.desktopNotificationsEnabled || event.key === keys.keepScreenAwakeEnabled) refresh();
            },
            { signal }
        );
        browser.addEventListener('pageshow', refresh, { signal });
        signal.addEventListener(
            'abort',
            () => {
                active = null;
                values = disabled;
                changes.clear();
            },
            { once: true }
        );
        refresh();
    };

    const set = (field: BrowserPreference, enabled: boolean): void => {
        const session = active;
        if (!session?.current()) throw createAbortError('Browser preference session expired');
        const key = session.keys[field];
        const result = enabled ? runtime.writeOptionalRecord('localStorage', key, true, 5, session.current) : runtime.removeOptionalRecord('localStorage', key, session.current);
        if (result.type === 'superseded' || !session.current()) throw createAbortError('Browser preference write superseded');
        if (result.type !== 'written' && result.type !== 'removed') throw new Error(`Browser preference storage ${result.type}`);
        refresh();
        if (values[field] !== enabled) throw new Error('Browser preference write could not be verified');
    };

    return {
        initialize,
        isCurrent: (): boolean => active?.current() === true,
        read: (): Readonly<typeof disabled> => (active?.current() ? values : disabled),
        subscribe: (listener: () => void) => changes.subscribe(listener),
        set
    };
};

export { createBrowserPreferences };
