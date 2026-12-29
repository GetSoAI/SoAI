/* SoAI - Shared UI session rendering [frontend/assets/ts/core/ui/modals/contentpreview/sessionRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deferUntilPresenceExitsSettle, finishPresenceAnimations } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { applyBusyState, applyButtonLabels, applyEditingUiState, applyTextEmptyDisableState } from '@core/ui/modals/contentpreview/modalButtons.ts';
import { applyContentPreviewHeaderDescription, requireContentPreviewHeaderColorContainer } from '@core/ui/modals/contentpreview/dom.ts';
import type { ContentPreviewMediaController } from '@core/ui/modals/contentpreview/mediaController.ts';
import type { ContentPreviewTextController } from '@core/ui/modals/contentpreview/textController.ts';
import type { ContentPreviewOpenRequest } from '@core/ui/modals/contentpreview/types.ts';

const clearContentPreviewHeaderColorToolkit = (modalRoot: HTMLElement, request: ContentPreviewOpenRequest | null): void => {
    if (request?.type === 'text') request.colorToolkit?.unmountHeaderColorToolkit();
    requireContentPreviewHeaderColorContainer(modalRoot).textContent = '';
};

const createContentPreviewRenderer = (textController: ContentPreviewTextController, mediaController: ContentPreviewMediaController) => {
    let pendingExit: (() => void) | null = null;

    const finishExit = (modalRoot: HTMLElement): void => {
        if (!pendingExit) return;
        finishPresenceAnimations(modalRoot);
        pendingExit();
    };

    const close = (modalRoot: HTMLElement, request: ContentPreviewOpenRequest | null): void => {
        if (pendingExit) return;
        const complete = (): void => {
            if (pendingExit !== complete) return;
            pendingExit = null;
            mediaController.dispose();
            textController.reset(modalRoot);
            clearContentPreviewHeaderColorToolkit(modalRoot, request);
            applyContentPreviewHeaderDescription(modalRoot, null);
        };
        pendingExit = complete;
        if (!deferUntilPresenceExitsSettle(modalRoot, complete)) {
            complete();
            return;
        }
        if (request?.type === 'audio' || request?.type === 'video') {
            const media = dom.resolve(request.type, modalRoot);
            if (media instanceof HTMLMediaElement) media.pause();
        }
    };

    const render = (modalRoot: HTMLElement, request: ContentPreviewOpenRequest, previousRequest: ContentPreviewOpenRequest | null): void => {
        if (request.type === 'text') mediaController.reset(modalRoot);
        clearContentPreviewHeaderColorToolkit(modalRoot, previousRequest);
        if (request.type === 'text') {
            textController.renderViewMode(modalRoot, request);
        } else {
            textController.reset(modalRoot);
            modalRoot.setAttribute('data-page-scope', request.scope);
            delete modalRoot.dataset['surfaceColor'];
            modalRoot.dataset['selectedColor'] = '';
            mediaController.render(modalRoot, request);
        }
        applyButtonLabels(modalRoot, request.labels);
        applyBusyState(modalRoot, false);
        if (request.type === 'text') applyTextEmptyDisableState(modalRoot, request);
        applyEditingUiState(modalRoot, request, false);
        applyContentPreviewHeaderDescription(modalRoot, request.headerDescription);
    };

    return { close, finishExit, render };
};

export { createContentPreviewRenderer, clearContentPreviewHeaderColorToolkit };
