/* SoAI - Chat sketch modal contracts [frontend/assets/ts/pages/chat/controllers/modals/sketch/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import type { PageFeedback } from '@core/routing/pages/basepagecore/PageFeedback.ts';

interface ChatSketchModalHost {
    readonly owner: PresentationOwner;
    feedback: Pick<PageFeedback, 'handle' | 'show'>;
    presenter: ModalPresenterApi;
    submit(file: File): void | Promise<void>;
}

type ChatSketchResizeTarget = Readonly<{
    displayWidth: number;
    sheetWidth: number;
    sheetHeight: number;
}>;

interface ChatSketchResizeHost {
    stage: HTMLElement;
    canvas: HTMLCanvasElement;
    grip: HTMLButtonElement;
    signal: AbortSignal;
    isEnabled(): boolean;
    onResize(target: ChatSketchResizeTarget): void;
}

export type { ChatSketchModalHost, ChatSketchResizeHost, ChatSketchResizeTarget };
