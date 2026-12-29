/* SoAI - Content preview modal runtime actions [frontend/assets/ts/core/ui/modals/contentpreview/runtimeActions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createBusyDisabledToken, setBusyDisabledState } from '@core/ui/controls/busyDisabledState.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { requireContentPreviewAttachButton, requireContentPreviewDownloadButton, requireContentPreviewEditButton } from '@core/ui/modals/contentpreview/dom.ts';
import { getWindowOpen } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { openAppRoute } from '@core/routing/router/openAppRoute.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';
import { maybeConfirmExternalOpen } from '@core/ui/modals/contentpreview/externalOpen.ts';
import type { ContentPreviewTextController } from '@core/ui/modals/contentpreview/textController.ts';
import type { ContentPreviewImageNavigation, ContentPreviewImageNavigationDirection, ContentPreviewOpenRequest, ContentPreviewTextRequest } from '@core/ui/modals/contentpreview/types.ts';

type ContentPreviewRuntimeActionDependencies = Readonly<{
    getCurrentRequest: () => ContentPreviewOpenRequest | null;
    getCurrentTextRequest: () => ContentPreviewTextRequest | null;
    getCurrentImageNavigation: () => ContentPreviewImageNavigation | null;
    beginImageNavigation: (direction: ContentPreviewImageNavigationDirection, loadingLabel: string) => void;
    cancelImageNavigation: () => void;
    requireModalRoot: () => HTMLElement;
    textController: ContentPreviewTextController;
}>;

type ContentPreviewRuntimeActions = Readonly<{
    handleDownload: () => Promise<void>;
    handleCopy: () => Promise<void>;
    handleAttach: () => Promise<void>;
    handleEnhance: () => Promise<void>;
    handleImageAction: (id: string | null) => Promise<void>;
    handleOpenSource: () => Promise<void>;
    prepareImageEdit: <Result>(prepare: (signal: AbortSignal) => Promise<Result>) => Promise<Result | null>;
    handleImagePrevious: () => Promise<void>;
    handleImageNext: () => Promise<void>;
    resetImageNavigation: () => void;
}>;

const createContentPreviewRuntimeActions = (dependencies: ContentPreviewRuntimeActionDependencies): ContentPreviewRuntimeActions => {
    type FileAction = 'attach' | 'download' | 'edit';
    type FileOperation = { controller: AbortController; button: HTMLButtonElement; token: string };
    const pending = new Map<FileAction, FileOperation>();
    const cancelFileActions = (): void => {
        for (const [action, operation] of pending) {
            pending.delete(action);
            operation.controller.abort();
            setBusyDisabledState(operation.button, { isBusy: false, token: operation.token });
        }
    };
    const windowOpen = getWindowOpen();
    let activeNavigation: AbortController | null = null;

    const runFileAction = async <Result>(action: FileAction, button: HTMLButtonElement, callback: (signal: AbortSignal) => Promise<Result> | Result): Promise<Result | null> => {
        if (activeNavigation !== null || pending.has(action)) return null;
        const controller = new AbortController();
        const token = setBusyDisabledState(button, { isBusy: true, createToken: createBusyDisabledToken });
        const operation = { controller, button, token };
        pending.set(action, operation);
        try {
            const result = await callback(controller.signal);
            return controller.signal.aborted ? null : result;
        } catch (error) {
            throwIfAborted(controller.signal);
            throw error;
        } finally {
            if (pending.get(action) === operation) {
                pending.delete(action);
                setBusyDisabledState(button, { isBusy: false, token });
            }
        }
    };

    const handleDownload = async (): Promise<void> => {
        const download = dependencies.getCurrentRequest()?.onRequestDownload;
        if (!download) return;
        await runFileAction('download', requireContentPreviewDownloadButton(dependencies.requireModalRoot()), async (signal) => {
            await download(signal);
            if (!signal.aborted) showNotification(i18n.t('common.notifications.downloadStarted'), 'download');
        });
    };

    const handleCopy = async (): Promise<void> => {
        const request = dependencies.getCurrentTextRequest();
        if (!request || !request.onRequestCopy) {
            return;
        }
        const modalRoot = dependencies.requireModalRoot();
        const draft = dependencies.textController.getDraftSnapshot(modalRoot);
        await request.onRequestCopy(draft ? draft.content : '');
    };

    const handleAttach = async (): Promise<void> => {
        const attach = dependencies.getCurrentRequest()?.onRequestAttach;
        if (attach) await runFileAction('attach', requireContentPreviewAttachButton(dependencies.requireModalRoot()), attach);
    };

    const prepareImageEdit = async <Result>(prepare: (signal: AbortSignal) => Promise<Result>): Promise<Result | null> => await runFileAction('edit', requireContentPreviewEditButton(dependencies.requireModalRoot()), prepare);

    const handleImageAction = async (id: string | null): Promise<void> => {
        const request = dependencies.getCurrentRequest();
        const action = request?.type === 'image' ? request.imageActions?.find((candidate) => candidate.id === id) : undefined;
        if (action !== undefined) await action.onRequest();
    };

    const handleEnhance = async (): Promise<void> => {
        const request = dependencies.getCurrentTextRequest();
        if (!request || !request.enhance) {
            return;
        }
        if (!request.enhance.isEnabledForBaseline(request.baseline)) {
            return;
        }
        await request.enhance.onRequestEnhance();
    };

    const handleOpenSource = async (): Promise<void> => {
        const request = dependencies.getCurrentRequest();
        if (!request || !request.openSourceUrl) {
            return;
        }
        const url = request.openSourceUrl;
        const confirmed = await maybeConfirmExternalOpen({ owner: request.owner, scope: request.scope, behavior: request.externalOpenBehavior, url });
        if (!confirmed) {
            return;
        }
        if (url.startsWith('#')) {
            openAppRoute(url);
            return;
        }
        windowOpen(url, '_blank', 'noopener,noreferrer');
    };

    let queuedDirection: ContentPreviewImageNavigationDirection | null = null;

    const resetImageNavigation = (): void => {
        cancelFileActions();
        activeNavigation?.abort();
        activeNavigation = null;
        queuedDirection = null;
    };

    const handleImageNavigation = async (direction: ContentPreviewImageNavigationDirection): Promise<void> => {
        if (!dependencies.getCurrentImageNavigation()) {
            return;
        }
        if (activeNavigation !== null) {
            queuedDirection = direction;
            return;
        }
        cancelFileActions();
        const controller = new AbortController();
        activeNavigation = controller;
        let nextDirection: ContentPreviewImageNavigationDirection | null = direction;
        try {
            while (nextDirection !== null && activeNavigation === controller) {
                const navigation = dependencies.getCurrentImageNavigation();
                if (!navigation) {
                    break;
                }
                const previousRequest = dependencies.getCurrentRequest();
                dependencies.beginImageNavigation(nextDirection, nextDirection === 'previous' ? navigation.previousLoadingPath : navigation.nextLoadingPath);
                if (nextDirection === 'previous') {
                    await navigation.onRequestPrevious(controller.signal);
                } else {
                    await navigation.onRequestNext(controller.signal);
                }
                if (activeNavigation !== controller) {
                    return;
                }
                if (previousRequest === dependencies.getCurrentRequest()) {
                    dependencies.cancelImageNavigation();
                    break;
                }
                nextDirection = queuedDirection;
                queuedDirection = null;
            }
        } catch (error) {
            if (activeNavigation === controller) {
                dependencies.cancelImageNavigation();
                throw error;
            }
        } finally {
            if (activeNavigation === controller) {
                activeNavigation = null;
                queuedDirection = null;
            }
        }
    };

    const handleImagePrevious = async (): Promise<void> => await handleImageNavigation('previous');

    const handleImageNext = async (): Promise<void> => await handleImageNavigation('next');

    return Object.freeze({
        handleDownload,
        handleCopy,
        handleAttach,
        handleEnhance,
        handleImageAction,
        handleOpenSource,
        prepareImageEdit,
        handleImagePrevious,
        handleImageNext,
        resetImageNavigation
    });
};

export { createContentPreviewRuntimeActions };
