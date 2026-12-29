/* SoAI - Session-scoped native notification admission [frontend/assets/ts/core/notifications/desktopDelivery.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dispatchCustomEvent, getDocument, getGlobalScope, getWindow } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { i18n } from '@core/i18n/index.ts';
import { isPageTerminating } from '@core/lifecycle/pageTermination.ts';
import { desktopPermission, DESKTOP_PERMISSION_CHANGED } from '@core/notifications/desktopPermission.ts';
import { MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX } from '@core/notifications/contracts.ts';
import { withAbortableTimeout } from '@core/primitives/withAbortableTimeout.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { StreamTaskRuntimeContract } from '@core/realtime/streammanager/actions/contracts.ts';
import type { TaskTerminalEvent } from '@core/realtime/streammanager/types.ts';
import { sha256Hex } from '@core/security/sha256.ts';
import type { StorageService } from '@core/storage/StorageService.ts';
import { DOWNLOAD_INSTALL_TYPES } from '@core/tasks/backgroundActivityPolicy.ts';
import { isCancelledTaskStatus, isTerminalTaskStatus, normalizeTaskStatusText } from '@core/tasks/operationPayloads.ts';
import { resolveTaskOperationTypeLabelText } from '@core/tasks/operationText.ts';
import { minutesToMs, secondsToMs } from '@core/time/durations.ts';
import { isJsonObject } from '@core/types/jsonValues.ts';

type Receipt = { id: string; time: number };
type Delivery = (identity: string, text: string) => void;
const LIMIT = 256;
const RECORD_LIMIT = 32768;
let capture: (() => Delivery | null) | null = null;

export const captureDesktopDelivery = (): Delivery | null => capture?.() ?? null;

export const initializeDesktopDelivery = (signal: AbortSignal, storage: StorageService, tasks: Pick<StreamTaskRuntimeContract, 'subscribeTerminalTasks'>): void => {
    const identity = storage.getAuthenticatedIdentity();
    if (!identity || signal.aborted) return;
    const browser = getWindow();
    const document = getDocument();
    const preferences = storage.browserPreferences;
    const key = `soai.ui.desktopDelivery.v1.${identity.userId}`;
    const open = new Set<Notification>();
    let receipts: Receipt[] = [];
    let generation = 0;
    let pending = 0;
    let retryAfter = 0;
    const eligible = (): boolean => !signal.aborted && !isPageTerminating() && document.visibilityState === 'hidden' && preferences.read().desktopNotificationsEnabled && desktopPermission() === 'granted' && Date.now() >= retryAfter;
    const release = (notification: Notification): boolean => {
        notification.onclose = null;
        notification.onclick = null;
        notification.onerror = null;
        return open.delete(notification);
    };
    const close = (notification: Notification): void => {
        if (release(notification)) notification.close();
    };
    const invalidate = (): void => {
        generation += 1;
        for (const notification of open) close(notification);
    };
    const failed = (error: Error): void => {
        if (Date.now() < retryAfter) return;
        retryAfter = Date.now() + secondsToMs(10);
        errorHandler.warn('DesktopNotifications', 'Native notification unavailable', error);
    };
    const present = (tag: string, body: string): void => {
        const options = { body, tag, silent: true, renotify: false };
        const notification = new (getGlobalScope().Notification)('SoAI', options);
        const oldest = open.values().next().value;
        if (oldest && open.size >= LIMIT) close(oldest);
        open.add(notification);
        notification.onclick = () => {
            close(notification);
            browser.focus();
        };
        notification.onclose = () => release(notification);
        notification.onerror = () => {
            if (release(notification)) failed(new Error('Browser rejected notification'));
        };
    };
    const deliver = async (version: number, eventId: string, text: string): Promise<void> => {
        if (!eventId || pending >= LIMIT || version !== generation || !eligible()) return;
        pending += 1;
        try {
            const id = sha256Hex(JSON.stringify([identity.userId, eventId]));
            const locks = browser.navigator.locks;
            const admit = (): void => {
                if (version !== generation || !eligible()) return;
                const now = Date.now();
                const recent = new Map<string, number>();
                const retain = (receipt: Receipt): void => {
                    if (receipt.time <= now && now - receipt.time < minutesToMs(10)) recent.set(receipt.id, receipt.time);
                };
                receipts.forEach(retain);
                if (locks) {
                    const result = storage.optionalRecords.readOptionalRecord('localStorage', key, RECORD_LIMIT);
                    if (result.type === 'value' && Array.isArray(result.value)) {
                        for (const item of result.value.slice(-LIMIT)) {
                            if (isJsonObject(item) && typeof item['id'] === 'string' && /^[a-f0-9]{64}$/.test(item['id']) && typeof item['time'] === 'number') retain({ id: item['id'], time: item['time'] });
                        }
                    }
                }
                if (recent.has(id)) return;
                receipts = Array.from(recent, ([id, time]) => ({ id, time })).sort((first, second) => first.time - second.time);
                const burst = receipts.filter((entry) => now - entry.time < secondsToMs(10));
                if (burst.length < 3) present(id, text);
                else if (burst.length === 3) present(sha256Hex(key), i18n.t('settings.preferences.behavior.summary'));
                receipts.push({ id, time: now });
                if (receipts.length > LIMIT) receipts = receipts.slice(-LIMIT);
                if (locks) {
                    const result = storage.optionalRecords.writeOptionalRecord('localStorage', key, receipts, RECORD_LIMIT, eligible);
                    if (result.type !== 'written' && result.type !== 'superseded') errorHandler.debug('DesktopNotifications', 'Cross-tab delivery record unavailable');
                }
            };
            if (locks) {
                await withAbortableTimeout((deadline) => runWithAbortSignalScope([signal, deadline], (current) => locks.request(key, { signal: current }, admit)), { timeoutMs: secondsToMs(5), timeoutMessage: 'Desktop notification admission timed out' });
            } else admit();
        } catch (error) {
            if (!isAbortError(error)) failed(ensureError(error));
        } finally {
            pending -= 1;
        }
    };
    capture = () => {
        if (!eligible()) return null;
        const version = generation;
        return (eventId, text) => terminateHandledPromise(deliver(version, eventId, text));
    };

    const terminal = (event: TaskTerminalEvent): void => {
        const operation = event.meta?.type;
        if (!operation || !DOWNLOAD_INSTALL_TYPES.includes(operation) || !event.taskId || event.meta?.['unobservedRecovery'] === true) return;
        if (event['userId'] !== undefined && String(event['userId']) !== identity.userId) return;
        if (event.meta?.['ownerType'] === 'user' && String(event.meta['ownerId']) !== identity.userId) return;
        const status = normalizeTaskStatusText(event.status);
        if (!isTerminalTaskStatus(status) || isCancelledTaskStatus(status) || event['cancelled'] === true || event.success !== (status === 'completed')) return;
        const prefix = operation === 'model-download' ? MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX : 'task:';
        captureDesktopDelivery()?.(prefix + event.taskId, `${resolveTaskOperationTypeLabelText(operation)} · ${event.success ? i18n.t('studio.status.completed') : i18n.t('studio.status.failed')}`);
    };
    let releaseTasks: (() => void) | null = null;
    const sync = (): void => {
        if (preferences.read().desktopNotificationsEnabled) {
            releaseTasks ??= tasks.subscribeTerminalTasks(terminal);
        } else if (releaseTasks) {
            releaseTasks();
            releaseTasks = null;
            invalidate();
        }
    };
    const unsubscribe = preferences.subscribe(sync);
    const permissionChanged = (): void => {
        if (desktopPermission() !== 'granted') invalidate();
        dispatchCustomEvent(DESKTOP_PERMISSION_CHANGED, null);
    };
    const observePermission = async (): Promise<void> => {
        if (!browser.navigator.permissions || desktopPermission() === 'unavailable') return;
        try {
            const status = await browser.navigator.permissions.query({ name: 'notifications' });
            if (!signal.aborted) status.addEventListener('change', permissionChanged, { signal });
        } catch (error) {
            errorHandler.debug('DesktopNotifications', 'Permission observation unavailable', ensureError(error));
        }
    };
    terminateHandledPromise(observePermission());
    document.addEventListener(
        'visibilitychange',
        () => {
            invalidate();
            dispatchCustomEvent(DESKTOP_PERMISSION_CHANGED, null);
        },
        { signal }
    );
    browser.addEventListener('pagehide', invalidate, { signal });
    signal.addEventListener(
        'abort',
        () => {
            capture = null;
            unsubscribe();
            releaseTasks?.();
            invalidate();
        },
        { once: true }
    );
    sync();
};
