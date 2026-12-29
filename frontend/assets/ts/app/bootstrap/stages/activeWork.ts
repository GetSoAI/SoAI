/* SoAI - Authenticated active work observation [frontend/assets/ts/app/bootstrap/stages/activeWork.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ScreenWakeLock } from '@core/environment/screenWakeLock.ts';
import { createMicrotaskScheduler } from '@core/primitives/microtaskScheduler.ts';
import type { StorageService } from '@core/storage/StorageService.ts';
import type { StreamTaskRuntimeContract } from '@core/realtime/streammanager/actions/contracts.ts';
import { DOWNLOAD_INSTALL_TYPES } from '@core/tasks/backgroundActivityPolicy.ts';
import type { ChatStreamService } from '@features/chat/chatstreamservice/service.ts';

export const observeActiveWork = (signal: AbortSignal, storage: StorageService, tasks: StreamTaskRuntimeContract, chat: ChatStreamService, lock: ScreenWakeLock): void => {
    const preferences = storage.browserPreferences;
    lock.initialize(signal, preferences.isCurrent);
    let stop: (() => void) | null = null;
    const sync = (): void => {
        if (!preferences.read().keepScreenAwakeEnabled) {
            stop?.();
            stop = null;
            return;
        }
        if (stop) return;
        let releaseDemand: (() => void) | null = null;
        let streaming = false;
        const reconcile = createMicrotaskScheduler(
            () => {
                if (streaming || tasks.hasRunningOperationsOfType(DOWNLOAD_INSTALL_TYPES)) {
                    releaseDemand ??= lock.demand();
                } else {
                    releaseDemand?.();
                    releaseDemand = null;
                }
            },
            { isDisposed: () => signal.aborted || stop !== dispose }
        );
        function dispose(): void {
            releaseChat();
            releaseTasks();
            releaseDemand?.();
        }
        stop = dispose;
        const releaseChat = chat.subscribeStreamingActivity((active) => {
            streaming = active;
            reconcile();
        });
        const releaseTasks = tasks.subscribeOperations((event) => {
            if (DOWNLOAD_INSTALL_TYPES.includes(event.type)) reconcile();
        });
        reconcile();
    };
    const unsubscribe = preferences.subscribe(sync);
    signal.addEventListener(
        'abort',
        () => {
            unsubscribe();
            stop?.();
        },
        { once: true }
    );
    sync();
};
