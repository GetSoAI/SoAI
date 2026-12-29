/* SoAI - Studio notification preference form and persistence [frontend/assets/ts/pages/studio/modals/notificationPreferenceDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { closest, dom } from '@core/dom/dom.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { FieldStateTracker } from '@core/forms/fieldStateTracker.ts';
import { i18n } from '@core/i18n/index.ts';
import type { SaveUnit } from '@core/save/public.ts';
import { NO_STUDIO_ACCESS } from '@core/studio/access.ts';
import { updateToggleLabel } from '@core/toggleSwitch.ts';
import { isJsonObject, type JsonObject } from '@core/types/jsonValues.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';

const NOTIFICATIONS_ENABLED = 'studio_notifications_enabled';

const readNotificationsEnabled = (preferences: JsonObject): boolean => {
    const settings = preferences['settings'];
    return isJsonObject(settings) && settings[NOTIFICATIONS_ENABLED] === true;
};

const createStudioNotificationPreference = ({ input, host, signal, reportSaveFailure, isLocked }: { input: HTMLInputElement; host: Pick<StudioPageHost, 'feedback' | 'preferencesApi' | 'state'> & { storage: Pick<StudioPageHost['storage'], 'getAuthenticatedIdentity'> }; signal: AbortSignal; reportSaveFailure: () => void; isLocked: () => boolean }): { unit: SaveUnit; load(): Promise<void>; sync(): void; clear(): void } => {
    let committed: boolean | null = null;
    const field = closest(input, '.form-group');
    const hint = field === null ? null : dom.resolve('.configuration-hint', field);
    const hintText = hint?.firstChild;
    if (!(hint instanceof HTMLElement) || !(hintText instanceof Text)) throw new Error('Studio job notifications require a configuration hint');
    hint.setAttribute('data-modal-localization-owner', 'session');
    const tracker = new FieldStateTracker({ getElement: () => input, getCurrentValue: () => input.checked, getOriginalValue: () => committed });
    const identity = host.storage.getAuthenticatedIdentity();
    const userId = Number(identity?.userId);
    const isCurrent = (): boolean => {
        const current = host.storage.getAuthenticatedIdentity();
        return !signal.aborted && identity !== null && current?.userId === identity.userId && current.windowId === identity.windowId && current.authEpoch === identity.authEpoch;
    };
    const sync = (): void => {
        const access = host.state.access;
        setControlDisabledState(input, committed === null || !access.receiveNotifications || isLocked());
        hintText.data = access !== NO_STUDIO_ACCESS && !access.receiveNotifications ? i18n.t('studio.configuration.notificationsPermissionRequired') : i18n.t('studio.configuration.notificationsHint');
        updateToggleLabel(input, { checked: input.checked });
        if (committed !== null) tracker.update(NOTIFICATIONS_ENABLED);
    };
    return {
        unit: {
            id: 'studio-job-notifications',
            hasChanges: () => committed !== null && input.checked !== committed,
            save: async () => {
                if (!isCurrent()) return { type: 'stop' };
                if (!host.state.access.receiveNotifications) {
                    reportSaveFailure();
                    return { type: 'stop' };
                }
                const submitted = input.checked;
                try {
                    const saved = await host.preferencesApi.update({ settings: { [NOTIFICATIONS_ENABLED]: submitted } }, { intendedUserId: userId, signal });
                    if (!isCurrent()) return { type: 'stop' };
                    if (readNotificationsEnabled(saved) !== submitted) throw new Error('Studio notification preference was not committed');
                    committed = submitted;
                    sync();
                    return undefined;
                } catch (error) {
                    if (isCurrent()) {
                        host.feedback.handle(ensureError(error), 'StudioNotificationPreferenceSave', { severity: 'warn' });
                        reportSaveFailure();
                    }
                    return { type: 'stop' };
                }
            }
        },
        load: async () => {
            if (!Number.isSafeInteger(userId) || userId <= 0 || !isCurrent()) return;
            try {
                const preferences = await host.preferencesApi.get({ signal });
                if (!isCurrent()) return;
                committed = readNotificationsEnabled(preferences);
                input.checked = committed;
            } catch (error) {
                if (isCurrent()) {
                    host.feedback.handle(ensureError(error), 'StudioNotificationPreferenceLoad', { severity: 'warn' });
                    host.feedback.warning(i18n.t('studio.configuration.notificationsLoadFailed'));
                }
            }
        },
        sync,
        clear: () => {
            hint.removeAttribute('data-modal-localization-owner');
            hintText.data = i18n.t('studio.configuration.notificationsHint');
            tracker.clearAll();
        }
    };
};

export { createStudioNotificationPreference };
