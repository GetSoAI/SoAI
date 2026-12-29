/* SoAI - Studio controller host over page lifecycle services [frontend/assets/ts/pages/studio/services/pageHostComposition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiClient } from '@core/api/service.ts';
import { isApplePlatform } from '@core/environment/public.ts';
import { isAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isLifecycleCancellationError } from '@core/errors/lifecycleCancellation.ts';
import type { PageMountScope } from '@core/routing/router/types.ts';
import type { StorageService } from '@core/storage/StorageService.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import type { StudioFeedback, StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import type { StudioUiRefs } from '@pages/studio/types.ts';

interface StudioPageHostSources {
    readonly state: StudioSessionState;
    readonly ui: StudioUiRefs;
    readonly api: ApiClient;
    readonly owner: PageMountScope;
    readonly signal: AbortSignal;
    readonly feedback: StudioFeedback;
    readonly storage: StorageService;
    readonly lifecycle: { runDetached(operation: string, task: (signal: AbortSignal) => Promise<void> | void): void };
    readonly resources: { on(target: EventTarget, event: string, handler: (event: Event) => void, options?: AddEventListenerOptions): () => void; setTimeout(callback: () => void, delay: number): number | null; clearTimer(timerId: number | null): void; readonly tracker: { requestAnimationFrame(callback: () => void): number } };
    readonly navigate: (route: string, parameters?: Record<string, string>) => void;
}

const createStudioPageHost = (sources: StudioPageHostSources): StudioPageHost => {
    const ui = sources.ui;
    let runSequence = 0;
    const signal = (): AbortSignal => sources.signal;
    const isCurrent = (): boolean => !sources.signal.aborted && sources.owner.admission.isCurrent();
    const announce = (text: string): void => {
        if (text === '' || !isCurrent()) return;
        ui.live.textContent = '';
        sources.resources.setTimeout(() => {
            if (isCurrent()) ui.live.textContent = text;
        }, 0);
    };
    const feedback: StudioFeedback = {
        success: (message, duration) => sources.feedback.success(message, duration),
        info: (message, duration) => sources.feedback.info(message, duration),
        error: (message, duration) => sources.feedback.error(message, duration),
        warning: (message) => {
            if (isCurrent() && message !== '') sources.feedback.warning(message);
        },
        handle: (error, label, options) => sources.feedback.handle(error, label, options?.severity === 'warn' ? { ...options, presentation: 'inline' } : options)
    };
    return {
        state: sources.state,
        ui,
        documentRef: ui.section.ownerDocument,
        api: sources.api,
        preferencesApi: sources.api.webui.preferences,
        owner: sources.owner,
        feedback,
        storage: sources.storage,
        isMac: isApplePlatform(),
        signal,
        isCurrent,
        canMutate: () => isCurrent() && sources.owner.admission.canMutate(),
        announce,
        run: (label, task) =>
            sources.lifecycle.runDetached(`${label}#${String((runSequence += 1))}`, async (detached) => {
                try {
                    if (isCurrent()) await runWithAbortSignalScope([detached, sources.signal], task);
                } catch (error) {
                    const runtimeError = ensureError(error);
                    if (isAbortError(runtimeError) || isLifecycleCancellationError(runtimeError) || !isCurrent()) return;
                    feedback.handle(runtimeError, label);
                }
            }),
        setTimer: (callback, delay) => sources.resources.setTimeout(callback, delay),
        clearTimer: (timerId) => sources.resources.clearTimer(timerId),
        frame: (callback) => {
            sources.resources.tracker.requestAnimationFrame(() => {
                if (isCurrent()) callback();
            });
        },
        listen: (target, type, listener, options) => sources.resources.on(target, type, listener, options),
        navigate: sources.navigate,
        confirm: (options) => requireDialogsService().showConfirmation({ ...options, owner: sources.owner, signal: signal() })
    };
};

export { createStudioPageHost };
