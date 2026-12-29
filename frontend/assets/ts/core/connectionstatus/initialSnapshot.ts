/* SoAI - Shared frontend connection status initial snapshot [frontend/assets/ts/core/connectionstatus/initialSnapshot.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import type { StatusSnapshot } from '@core/connectionstatus/types.ts';

interface WaitForInitialSnapshotOptions {
    timeout: number;
    checkAccess: (signal: AbortSignal) => Promise<boolean>;
    hasCurrentStatus: () => boolean;
    getSnapshot: () => StatusSnapshot | null;
    isAuthenticated: () => boolean;
    setTimer: (handler: () => void, delay: number) => number | null;
    clearTimer: (timerId: number | null) => void;
    addWaiter: (waiter: { resolve: () => void; reject: (error: Error) => void }) => () => void;
    ensureStream: () => Promise<void> | null;
}

const waitForInitialConnectionSnapshot = async (options: WaitForInitialSnapshotOptions): Promise<StatusSnapshot | null> => {
    if (!options.isAuthenticated()) {
        return null;
    }
    return new Promise((resolve, reject) => {
        const permission = new AbortController();
        let removeWaiter: (() => void) | null = null;
        let authorized = false;
        let completed = false;
        let timer: number | null = null;
        const finish = (callback: () => void): void => {
            if (completed) {
                return;
            }
            completed = true;
            permission.abort();
            removeWaiter?.();
            if (timer !== null) {
                options.clearTimer(timer);
            }
            callback();
        };
        const waiter = {
            resolve: (): void => {
                if (completed) return;
                if (authorized) finish(() => resolve(options.getSnapshot()));
                else {
                    removeWaiter?.();
                    removeWaiter = options.addWaiter(waiter);
                }
            },
            reject: (error: Error): void => finish(() => reject(error))
        };
        if (options.timeout > 0) {
            timer = options.setTimer(() => waiter.reject(new Error('Timed out while waiting for system status')), options.timeout);
        }
        removeWaiter = options.addWaiter(waiter);
        void options
            .checkAccess(permission.signal)
            .then((allowed) => {
                if (completed) return;
                if (!allowed || !options.isAuthenticated()) {
                    finish(() => resolve(null));
                    return;
                }
                authorized = true;
                if (options.hasCurrentStatus()) {
                    waiter.resolve();
                    return;
                }
                const task = options.ensureStream();
                if (!task) {
                    waiter.reject(new Error('Stream manager unavailable'));
                    return;
                }
                void task.catch((error) => waiter.reject(ensureError(error)));
            })
            .catch((error) => waiter.reject(ensureError(error)));
    });
};

export { waitForInitialConnectionSnapshot };
