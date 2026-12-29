/* SoAI - Shared editor control resolution and mode presence [frontend/assets/ts/core/drawing/editorDom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence, isPresenceExiting, prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import type { DrawingDraftState } from '@core/drawing/editorContracts.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import type { DrawingText } from '@core/drawing/drawingRecords.ts';
import type { UiFontId } from '@core/ui/fontCatalog.ts';
import { dom } from '@core/dom/dom.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import type { DrawingToolType } from '@core/drawing/drawingCatalog.ts';
import { DRAWING_ACTIONS } from '@core/drawing/editorActions.ts';

const requireDrawingElement = <T extends HTMLElement>(root: HTMLElement, selector: string, constructor: new (...inputArguments: never[]) => T): T => {
    const element = dom.resolve(selector, root);
    if (!(element instanceof constructor)) throw new Error(`Drawing editor control is missing: ${selector}`);
    return element;
};

const resolveDrawingControls = (root: HTMLElement, id: string) => {
    const toolAction = (action: string): string => `[data-action="${action}"]`;
    return {
        tools: dom.resolveAll(toolAction(DRAWING_ACTIONS.SELECT_TOOL), root),
        swatches: dom.resolveAll(toolAction(DRAWING_ACTIONS.SELECT_COLOR), root),
        pen: requireDrawingElement(root, modalUiSelector(id, 'tool-pen'), HTMLButtonElement),
        textTool: requireDrawingElement(root, modalUiSelector(id, 'tool-text'), HTMLButtonElement),
        pan: dom.resolve(toolAction(DRAWING_ACTIONS.PAN), root),
        status: requireDrawingElement(root, modalUiSelector(id, 'status'), HTMLElement),
        color: requireDrawingElement(root, modalUiSelector(id, 'color'), HTMLInputElement),
        size: requireDrawingElement(root, modalUiSelector(id, 'size'), HTMLInputElement),
        sizeValue: requireDrawingElement(root, modalUiSelector(id, 'size-value'), HTMLOutputElement),
        sizePreview: requireDrawingElement(root, modalUiSelector(id, 'size-preview'), HTMLElement),
        undo: requireDrawingElement(root, modalUiSelector(id, 'undo'), HTMLButtonElement),
        redo: requireDrawingElement(root, modalUiSelector(id, 'redo'), HTMLButtonElement),
        clear: requireDrawingElement(root, modalUiSelector(id, 'clear'), HTMLButtonElement),
        toolsPanel: requireDrawingElement(root, '[data-drawing-tools]', HTMLElement),
        textPanel: requireDrawingElement(root, '[data-drawing-text-tools]', HTMLElement),
        text: requireDrawingElement(root, '[data-drawing-value]', HTMLTextAreaElement),
        textAdd: requireDrawingElement(root, modalUiSelector(id, 'text-add'), HTMLButtonElement),
        textDone: requireDrawingElement(root, modalUiSelector(id, 'text-done'), HTMLButtonElement),
        font: requireDrawingElement(root, modalUiSelector(id, 'text-font'), HTMLSelectElement),
        textColor: requireDrawingElement(root, '[data-drawing-text-color]', HTMLInputElement),
        textSize: requireDrawingElement(root, modalUiSelector(id, 'text-size'), HTMLInputElement),
        textSizeValue: requireDrawingElement(root, modalUiSelector(id, 'text-size-value'), HTMLOutputElement)
    };
};

type DrawingControls = ReturnType<typeof resolveDrawingControls>;

const setDrawingControlPresence = (element: HTMLElement, visible: boolean): void => {
    const exiting = isPresenceExiting(element);
    if (visible) {
        if (!element.hidden && !exiting) return;
        element.hidden = false;
        const enter = prepareEnterWithPresence(element, true, true);
        element.inert = false;
        enter();
    } else if (!element.hidden && !exiting) {
        exitWithPresence(element, null, (control) => {
            control.hidden = true;
            control.inert = true;
        });
    }
};

const projectDrawingTextControls = (controls: DrawingControls, text: DrawingText, selectedColor: string, pendingFont?: UiFontId): void => {
    if (controls.text.value !== text.value) controls.text.value = text.value;
    controls.text.toggleAttribute('data-multiline', text.value.includes('\n'));
    controls.font.value = pendingFont ?? text.font;
    controls.font.setAttribute('aria-busy', String(pendingFont !== undefined));
    controls.textColor.value = selectedColor;
    controls.textSize.value = String(text.size);
    controls.textSizeValue.value = String(text.size);
};

const projectDrawingStyle = (controls: DrawingControls, canvas: HTMLCanvasElement, tool: DrawingToolType, color: string, size: number, pan: boolean, editingText: boolean): void => {
    for (const button of controls.tools) button.setAttribute('aria-pressed', String(!pan && button instanceof HTMLElement && button.dataset['sketchTool'] === tool));
    for (const button of controls.swatches) button.setAttribute('aria-pressed', String(button instanceof HTMLElement && button.dataset['sketchColor'] === color));
    controls.pan?.setAttribute('aria-pressed', String(pan));
    canvas.dataset['drawingTool'] = editingText ? 'text' : pan ? 'pan' : tool;
    controls.color.value = color;
    controls.size.value = String(size);
    controls.sizeValue.value = String(size);
    controls.sizePreview.dataset['drawingTool'] = tool;
    controls.sizePreview.style.setProperty('--drawing-size', `${size}px`);
    controls.sizePreview.style.setProperty('--drawing-swatch-color', color);
};

interface DrawingHistoryControls {
    canUndo(): boolean;
    canRedo(): boolean;
}

const projectDrawingHistory = (controls: DrawingControls, save: HTMLButtonElement, history: DrawingHistoryControls, draft: DrawingDraftState): void => {
    setControlDisabledState(controls.undo, draft.busy || !history.canUndo());
    setControlDisabledState(controls.redo, draft.busy || !history.canRedo());
    setControlDisabledState(controls.clear, draft.busy || draft.editingText || !draft.dirty);
    if (!draft.busy) setControlDisabledState(save, !draft.canSave);
    controls.toolsPanel.inert = draft.editingText || draft.busy;
};

export { projectDrawingHistory, projectDrawingStyle, projectDrawingTextControls, requireDrawingElement, resolveDrawingControls, setDrawingControlPresence };
export type { DrawingControls };
