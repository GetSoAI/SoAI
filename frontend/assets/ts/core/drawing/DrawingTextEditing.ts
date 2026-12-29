/* SoAI - Drawing annotation drafts, selection and formatting [frontend/assets/ts/core/drawing/DrawingTextEditing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { i18n } from '@core/i18n/index.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { DEFAULT_UI_FONT, isUiFontId, type UiFontId } from '@core/ui/fontCatalog.ts';
import type { DrawingCanvas } from '@core/drawing/DrawingCanvas.ts';
import { DrawingTextSelection } from '@core/drawing/DrawingTextSelection.ts';
import type { DrawingDocument } from '@core/drawing/DrawingDocument.ts';
import { DRAWING_FONTS, normalizeDrawingColor, type DrawingFreehandToolType, type DrawingShapeType } from '@core/drawing/drawingCatalog.ts';
import { drawingTextColorAt, recolorDrawingText, replaceDrawingTextValue, sameDrawingText, type DrawingText } from '@core/drawing/drawingRecords.ts';
import type { DrawingEditorMount } from '@core/drawing/editorContracts.ts';
import { projectDrawingTextControls, type DrawingControls } from '@core/drawing/editorDom.ts';
import { hitDrawingText, sourcePointFromPointer, visibleDrawingOrigin } from '@core/drawing/sourceGeometry.ts';

interface DrawingTextEditingHost {
    mount: Pick<DrawingEditorMount, 'root' | 'canvas' | 'layer' | 'viewport'>;
    controls: DrawingControls;
    projection: DrawingCanvas;
    history: Pick<DrawingDocument<DrawingFreehandToolType, DrawingShapeType>, 'visibleText' | 'visibleLayer' | 'commitText' | 'hasContent'>;
    signal: AbortSignal;
    canInteract(): boolean;
    onChange(): void;
    onCapacityRejected(): void;
}

class DrawingTextEditing {
    readonly #host: DrawingTextEditingHost;
    readonly #selection: DrawingTextSelection;
    #textInput: HTMLTextAreaElement;
    #draft: DrawingText | null = null;
    #nextId = 0;
    #sampleRefresh: AbortController | null = null;
    #fontChange: { font: UiFontId; controller: AbortController } | null = null;

    constructor(host: DrawingTextEditingHost) {
        this.#host = host;
        this.#textInput = host.controls.text;
        const { canvas, layer, viewport, root } = host.mount;
        this.#selection = new DrawingTextSelection({
            canvas,
            layer,
            viewport,
            signal: host.signal,
            getDraft: () => this.#draft,
            isCommitted: (id) => host.history.visibleText().some((text) => text.id === id),
            measure: (text) => host.projection.measureText(this.#displayText(text)),
            fontFamily: (text) => host.projection.fontFamily(text.font),
            change: (text) => {
                const draft = this.#draft;
                if (draft?.id === text.id) this.#update({ ...text, font: draft.font });
            }
        });
        bindEventGroup(
            [
                { target: canvas, type: 'pointerdown', listener: (event) => this.#place(event) },
                { target: canvas, type: 'keydown', listener: (event) => this.#selectWithKeyboard(event) },
                { target: root, type: 'focusin', listener: (event) => this.#selectTextInput(event.target) },
                { target: root, type: 'select', listener: (event) => this.#selectTextInput(event.target) },
                { target: root, type: 'input', listener: (event) => this.#format(event) }
            ],
            host.signal
        );
        root.ownerDocument.fonts?.addEventListener('loadingdone', this.#refreshFonts, { signal: host.signal });
    }

    get active(): boolean {
        return this.#draft !== null;
    }

    hasChanges(): boolean {
        const draft = this.#draft;
        if (!draft) return false;
        const prior = this.#host.history.visibleText().find((text) => text.id === draft.id);
        return prior ? !sameDrawingText(draft, prior) : draft.value.trim().length > 0;
    }

    canSave(hasContent: boolean): boolean {
        if (this.#fontChange !== null) return false;
        return this.#draft ? Boolean(this.#draft.value.trim()) || this.#host.history.hasContent(this.#draft.id) : hasContent;
    }

    open(color: string): void {
        const { canvas } = this.#host.mount;
        canvas.tabIndex = 0;
        canvas.setAttribute('aria-keyshortcuts', 'ArrowUp ArrowDown Enter');
        canvas.setAttribute('aria-description', i18n.t('drawing.selectText'));
        this.#activate(this.#create(color), true);
    }

    add(): void {
        const draft = this.#draft;
        if (draft && this.commit()) this.#activate(this.#create(draft.color, draft), true);
    }

    delete(): void {
        const draft = this.#draft;
        if (draft && this.commit(true)) this.#activate(this.#host.history.visibleText().at(-1) ?? this.#create(draft.color), true);
    }

    commit(remove = false): boolean {
        const draft = this.#draft;
        if (!draft || (!remove && this.#fontChange !== null)) return false;
        const accepted = this.#host.history.commitText(draft.id, !remove && draft.value.trim() ? draft : null);
        if (accepted.type === 'capacity-rejected') {
            this.#host.onCapacityRejected();
            return false;
        }
        this.#host.controls.status.hidden = true;
        return true;
    }

    close(): void {
        this.#sampleRefresh?.abort();
        this.#sampleRefresh = null;
        this.#cancelFontChange();
        this.#host.controls.status.hidden = true;
        this.#removeKeyboardAccess();
        this.#selection.cancelGesture(false);
        this.#selection.finishInlineEdit();
        this.#draft = null;
        this.#selection.project(null);
        this.#host.projection.setScene(this.#host.history.visibleLayer());
    }

    dispose(): void {
        this.#sampleRefresh?.abort();
        this.#sampleRefresh = null;
        this.#cancelFontChange();
        if (this.active) this.#removeKeyboardAccess();
        this.#selection.dispose();
    }

    #removeKeyboardAccess(): void {
        const { canvas } = this.#host.mount;
        canvas.removeAttribute('tabindex');
        canvas.removeAttribute('aria-keyshortcuts');
        canvas.removeAttribute('aria-description');
    }

    readonly #refreshFonts = (): void => {
        this.#host.projection.refreshFonts();
        this.#selection.project(this.#draft);
    };

    #create(color: string, after?: DrawingText): DrawingText {
        const { canvas, viewport } = this.#host.mount;
        const size = after?.size ?? Math.min(128, Math.max(1, Math.round(canvas.width / 20)));
        const anchor = after?.value.trim() ? { ...after, ...this.#host.projection.measureText(after), handlesViewportHeight: this.#selection.handlesViewportHeight() } : undefined;
        return { id: ++this.#nextId, value: '', color, font: after?.font ?? DEFAULT_UI_FONT, size, ...visibleDrawingOrigin(canvas, viewport, anchor) };
    }

    #activate(draft: DrawingText, focusText: boolean): void {
        this.#cancelFontChange();
        this.#selection.cancelGesture(false);
        this.#selection.finishInlineEdit();
        this.#textInput = this.#host.controls.text;
        this.#textInput.setSelectionRange(0, 0);
        this.#update(draft);
        if (focusText) this.#host.controls.text.focus({ preventScroll: true });
    }

    #format(event: Event): void {
        const draft = this.#draft;
        if (!draft || !this.#host.canInteract() || this.#selection.isDragging()) return;
        const { controls } = this.#host;
        if (this.#isTextInput(event.target)) {
            this.#textInput = event.target;
            this.#update(replaceDrawingTextValue(draft, event.target.value, event.target.selectionEnd));
        }
        if (event.target === controls.font && isUiFontId(controls.font.value) && DRAWING_FONTS.includes(controls.font.value)) terminateHandledPromise(this.#selectFont(draft, controls.font.value));
        if (event.target === controls.textColor) {
            const color = normalizeDrawingColor(controls.textColor.value);
            if (color !== null) this.#update(recolorDrawingText(draft, color, this.#textInput.selectionStart, this.#textInput.selectionEnd));
        }
        if (event.target === controls.textSize) this.#update({ ...draft, size: controls.textSize.valueAsNumber });
    }

    #isTextInput(target: EventTarget | null): target is HTMLTextAreaElement {
        return target === this.#host.controls.text || this.#selection.isEditor(target);
    }

    #selectTextInput(target: EventTarget | null): void {
        const draft = this.#draft;
        const { controls } = this.#host;
        if (!draft || !this.#isTextInput(target)) return;
        if (target !== target.ownerDocument.activeElement) return;
        this.#textInput = target;
        controls.textColor.value = this.#selectedColor(draft);
    }

    #selectedColor(draft: DrawingText): string {
        const { selectionStart, selectionEnd } = this.#textInput;
        return selectionStart === selectionEnd ? draft.color : drawingTextColorAt(draft, selectionStart);
    }

    #cancelFontChange(): void {
        this.#fontChange?.controller.abort();
        this.#fontChange = null;
    }

    async #selectFont(draft: DrawingText, font: UiFontId): Promise<void> {
        this.#cancelFontChange();
        const { controls, projection } = this.#host;
        controls.status.hidden = true;
        if (font === draft.font) {
            this.#projectControls(draft);
            return;
        }
        const controller = new AbortController();
        this.#fontChange = { font, controller };
        this.#projectControls(draft);
        let current = draft;
        try {
            for (;;) {
                const sample = this.#displayText({ ...current, font });
                await projection.loadFonts([sample], controller.signal);
                if (controller.signal.aborted || this.#draft === null) return;
                current = this.#draft;
                if (this.#displayText(current).value === sample.value) break;
            }
        } catch (error) {
            if (controller.signal.aborted) return;
            errorHandler.debug('DrawingTextEditing', 'Selected font could not be loaded', ensureError(error));
            this.#fontChange = null;
            if (this.#draft !== null) this.#projectControls(this.#draft);
            controls.status.textContent = i18n.t('drawing.fontLoadFailed');
            controls.status.hidden = false;
            return;
        }
        this.#fontChange = null;
        this.#update({ ...current, font });
    }

    #selectWithKeyboard(event: Event): void {
        const draft = this.#draft;
        if (!(event instanceof KeyboardEvent) || !draft || !this.#host.canInteract() || this.#selection.isDragging() || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
        if (event.key === 'Enter') {
            event.preventDefault();
            this.#selection.editInlineText();
            return;
        }
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
        event.preventDefault();
        const entries = this.#host.history.visibleText();
        if (entries.length === 0) return;
        const current = entries.findIndex((text) => text.id === draft.id);
        const next = event.key === 'ArrowDown' ? (current + 1) % entries.length : current <= 0 ? entries.length - 1 : current - 1;
        const entry = entries[next];
        if (entry && entry.id !== draft.id && this.commit()) this.#activate(entry, false);
    }

    #place(event: Event): void {
        const draft = this.#draft;
        if (!(event instanceof PointerEvent) || !draft || !this.#host.canInteract() || this.#selection.isDragging() || !event.isPrimary || event.button !== 0) return;
        event.preventDefault();
        const { canvas } = this.#host.mount;
        const point = sourcePointFromPointer(canvas, event);
        const committed = this.#host.history.visibleText();
        const measure = (text: DrawingText) => this.#host.projection.measureText(text);
        const match = hitDrawingText(this.#host.history.visibleText(draft), point, measure) ?? (draft.value.trim() ? undefined : hitDrawingText([this.#displayText(draft)], point, measure));
        if (match) {
            if (match.id !== draft.id) {
                if (!this.commit()) return;
                this.#activate(match, false);
            }
            this.#selection.beginMove(event);
        } else {
            this.#selection.finishInlineEdit();
            if (!draft.value.trim() && !committed.some((entry) => entry.id === draft.id)) this.#update({ ...draft, x: Math.min(point.x, canvas.width - 1), y: Math.min(point.y, canvas.height - 1) });
        }
    }

    #displayText(text: DrawingText): DrawingText {
        return text.value.trim() ? text : { ...text, value: i18n.t('drawing.textPlaceholder'), colorRanges: [] };
    }

    #projectControls(draft: DrawingText): void {
        const { controls } = this.#host;
        const pendingFont = this.#fontChange?.font;
        projectDrawingTextControls(controls, draft, this.#selectedColor(draft), pendingFont);
        setControlDisabledState(controls.textDone, pendingFont !== undefined);
        setControlDisabledState(controls.textAdd, pendingFont !== undefined);
        this.#host.onChange();
    }

    #update(draft: DrawingText): void {
        const valueChanged = this.#draft?.id !== draft.id || this.#draft.value !== draft.value;
        this.#draft = draft;
        const { controls, history, projection } = this.#host;
        if (valueChanged) {
            this.#sampleRefresh?.abort();
            const request = new AbortController();
            this.#sampleRefresh = request;
            const { signal } = request;
            const isCurrent = () => !signal.aborted && this.#draft?.id === draft.id && this.#draft.font === draft.font;
            terminateHandledPromise(
                projection.loadFonts([this.#displayText(draft)], signal).then(
                    () => {
                        if (isCurrent()) this.#refreshFonts();
                    },
                    () => {
                        if (!isCurrent() || this.#fontChange !== null) return;
                        controls.status.textContent = i18n.t('drawing.fontLoadFailed');
                        controls.status.hidden = false;
                    }
                )
            );
        }
        projection.setScene(history.visibleLayer(draft), draft.value.trim() ? null : this.#displayText(draft));
        this.#selection.project(draft);
        this.#projectControls(draft);
    }
}

export { DrawingTextEditing };
