/* SoAI - Translate workspace editor and action bindings [frontend/assets/ts/pages/translate/controllers/workspaceInputDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import type { DataActionEventMap } from '@core/dom/dataActionBinding.ts';
import type { PageResources } from '@core/routing/pages/basepagecore/PageResources.ts';
import type { TranslateActionId } from '@pages/translate/actions.ts';
import type { WorkspaceController } from '@pages/translate/controllers/WorkspaceController.ts';
import { swappedWorkspaceDraft, workspaceEditorText, workspaceRecoveryNeeded } from '@pages/translate/controllers/workspaceDomain.ts';
import type { WorkspaceControls, WorkspaceEditorState } from '@pages/translate/types.ts';

interface WorkspaceInputBindings {
    ui: WorkspaceControls;
    controller: WorkspaceController;
    editor: WorkspaceEditorState;
    resources: PageResources;
    render(): void;
    scheduleSave(): void;
    finishComposition(): void;
    copyToClipboard(text: string): Promise<void>;
}

const createWorkspaceInputEvents = ({ ui, controller, editor, resources, render, scheduleSave, finishComposition, copyToClipboard }: WorkspaceInputBindings) => {
    let selection: { start: number; end: number; direction: 'forward' | 'backward' | 'none' } | null = null;
    const editText = (): void => {
        const draft = controller.draft;
        const savedText = workspaceEditorText(draft?.text ?? '');
        if (draft !== null && ui.text.value !== savedText) {
            if (controller.edit({ ...draft, text: ui.text.value })) scheduleSave();
            else {
                ui.text.value = savedText;
                if (selection !== null) ui.text.setSelectionRange(selection.start, selection.end, selection.direction);
            }
        }
        render();
        selection = null;
    };
    const captureSelection = (): void => {
        selection = { start: ui.text.selectionStart, end: ui.text.selectionEnd, direction: ui.text.selectionDirection };
    };
    resources.on(ui.text, 'beforeinput', () => {
        if (!editor.composing) captureSelection();
    });
    resources.on(ui.text, 'compositionstart', () => {
        captureSelection();
        editor.composing = true;
        render();
    });
    resources.on(ui.text, 'compositionend', () => {
        editor.composing = false;
        editText();
        finishComposition();
    });
    resources.on(ui.text, 'keydown', (event) => {
        if (!(event instanceof KeyboardEvent) || event.defaultPrevented || event.key !== 'Enter' || (!event.ctrlKey && !event.metaKey) || event.altKey || event.shiftKey || event.isComposing || editor.composing) return;
        event.preventDefault();
        if (!event.repeat) ui.submit.click();
    });
    return {
        input: {
            onAction: ({ action, event }) => {
                if (action !== 'text') return;
                if (editor.composing || (event instanceof InputEvent && event.isComposing)) render();
                else editText();
            }
        },
        change: {
            onAction: ({ action }) => {
                const draft = controller.draft;
                if (draft === null) return;
                if (action === 'source' && controller.edit({ ...draft, sourceLanguage: ui.source.value })) scheduleSave();
                if (action === 'target' && controller.edit({ ...draft, targetLanguage: ui.target.value })) scheduleSave();
                if (action === 'model' && !controller.models.unavailable && controller.edit({ ...draft, model: ui.model.value || null })) scheduleSave();
            }
        },
        click: {
            onAction: async ({ action }) => {
                const draft = controller.draft;
                if (action === 'submit') {
                    const recoveryNeeded = workspaceRecoveryNeeded(controller);
                    if (controller.workspace?.taskId != null) {
                        if (recoveryNeeded && !editor.composing) await controller.refresh();
                    } else if (controller.canRetrySubmission) await controller.submit();
                    else if (recoveryNeeded) {
                        if (!editor.composing) await controller.reconcile();
                    } else await controller.submit();
                }
                if (action === 'stop') await controller.stop();
                if (action === 'reload') await controller.loadSaved();
                if (action === 'copy' && controller.output !== null) await copyToClipboard(controller.output);
                if (action === 'copyDraft' && draft !== null) await copyToClipboard(draft.text);
                if (action === 'clear' && draft !== null && controller.edit({ ...draft, text: '', sourceLanguage: 'auto' })) scheduleSave();
                if (action === 'swap' && controller.canEdit && !editor.composing) {
                    const next = swappedWorkspaceDraft(draft, controller.output, controller.limit);
                    if (next === null) return;
                    let swapped = false;
                    const motion = captureReorderMotion(ui.panes, (pane) => ((pane === ui.sourcePane) !== swapped ? 'source' : 'target'), [], '.translate-pane');
                    if (!controller.edit(next)) return;
                    swapped = true;
                    editor.swapMotion = motion;
                    scheduleSave();
                }
            }
        }
    } satisfies DataActionEventMap<TranslateActionId>;
};

export { createWorkspaceInputEvents };
