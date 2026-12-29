/* SoAI - Translate workspace DOM and editor state [frontend/assets/ts/pages/translate/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ReorderMotion } from '@core/animations/reorderMotion.ts';

interface WorkspaceControls {
    root: HTMLElement;
    panes: HTMLElement;
    sourcePane: HTMLElement;
    text: HTMLTextAreaElement;
    sourceCount: HTMLElement;
    source: HTMLSelectElement;
    target: HTMLSelectElement;
    model: HTMLSelectElement;
    submit: HTMLButtonElement;
    stop: HTMLButtonElement;
    swap: HTMLButtonElement;
    clear: HTMLButtonElement;
    copy: HTMLButtonElement;
    copyDraft: HTMLButtonElement;
    reload: HTMLButtonElement;
    output: HTMLTextAreaElement;
    outputSpinner: HTMLElement;
    status: HTMLElement;
}

interface WorkspaceEditorState {
    composing: boolean;
    swapMotion: ReorderMotion | null;
}

export type { WorkspaceControls, WorkspaceEditorState };
