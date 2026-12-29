/* SoAI - Chat sketch sheet and attachment host [frontend/assets/ts/pages/chat/controllers/modals/sketch/ChatSketchModalController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { DrawingEditor } from '@core/drawing/DrawingEditor.ts';
import { DRAWING_LIMITS } from '@core/drawing/drawingCatalog.ts';
import { requireDrawingElement } from '@core/drawing/editorDom.ts';
import { i18n } from '@core/i18n/index.ts';
import { attachBeforeCloseConfirmationGuard, attachPendingOperationCloseGuard } from '@core/modals/closeGuard.ts';
import { showUnsavedChangesConfirmation } from '@core/modals/unsavedChangesConfirmation.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import { CHAT_SKETCH_BACKGROUND_COLOR, CHAT_SKETCH_CANVAS_HEIGHT, CHAT_SKETCH_CANVAS_MAX_EXTENT, CHAT_SKETCH_CANVAS_WIDTH, CHAT_SKETCH_FILE_NAME, CHAT_SKETCH_FILE_TYPE, CHAT_SKETCH_MODAL_ID } from '@features/chat/public.ts';
import { SketchResizeController } from '@pages/chat/controllers/modals/sketch/SketchResizeController.ts';
import type { ChatSketchModalHost } from '@pages/chat/controllers/modals/sketch/types.ts';

class ChatSketchModalController {
    readonly #editor: DrawingEditor;
    readonly #resize: SketchResizeController;
    readonly #detachGuards: ReadonlyArray<() => void>;

    constructor(host: ChatSketchModalHost, modal: HTMLElement, signal: AbortSignal) {
        const selector = (token: string): string => modalUiSelector(CHAT_SKETCH_MODAL_ID, token);
        const canvas = requireDrawingElement(modal, selector('canvas'), HTMLCanvasElement);
        const stage = requireDrawingElement(modal, selector('stage'), HTMLElement);
        const frame = requireDrawingElement(modal, '.chat-sketch-frame', HTMLElement);
        const grip = requireDrawingElement(modal, selector('resize'), HTMLButtonElement);
        const attach = requireDrawingElement(modal, selector('attach'), HTMLButtonElement);
        this.#editor = new DrawingEditor(
            { id: CHAT_SKETCH_MODAL_ID, root: modal, canvas, layer: frame, viewport: stage, saveButton: attach, resizeHandle: grip },
            {
                surface: { width: CHAT_SKETCH_CANVAS_WIDTH, height: CHAT_SKETCH_CANVAS_HEIGHT, source: { type: 'sheet', color: CHAT_SKETCH_BACKGROUND_COLOR } },
                surfaceLimits: { side: CHAT_SKETCH_CANVAS_MAX_EXTENT, pixels: CHAT_SKETCH_CANVAS_MAX_EXTENT ** 2 },
                historyLimits: DRAWING_LIMITS,
                signal,
                useDisplayStrokeWidth: true,
                canInteract: () => !this.#resize.isResizing(),
                onDraftChange: () => {},
                save: async (blob) => await host.submit(new File([blob], CHAT_SKETCH_FILE_NAME, { type: CHAT_SKETCH_FILE_TYPE })),
                onSaveError: (error) => {
                    host.feedback.handle(error, 'Chat sketch export failed', { notify: false });
                    host.feedback.show(i18n.t('chat.sketch.exportFailed'), 'error');
                }
            }
        );
        this.#resize = new SketchResizeController({
            stage,
            canvas,
            grip,
            signal,
            isEnabled: () => this.#editor.isInteractionIdle(),
            onResize: (target) => this.#editor.resize(target.sheetWidth, target.sheetHeight)
        });
        this.#detachGuards = [
            attachPendingOperationCloseGuard({ modal, presenter: host.presenter, isPending: () => this.#editor.draft.busy }),
            attachBeforeCloseConfirmationGuard({
                modal,
                presenter: host.presenter,
                modalId: CHAT_SKETCH_MODAL_ID,
                shouldConfirmClose: () => this.#editor.draft.dirty && !this.#editor.draft.busy,
                confirmClose: () => showUnsavedChangesConfirmation({ owner: host.owner, message: i18n.t('chat.sketch.discardConfirm'), confirmText: i18n.t('chat.sketch.discard') })
            })
        ];
    }

    dispose(): void {
        for (const detach of this.#detachGuards) detach();
        this.#resize.dispose();
        this.#editor.dispose();
    }
}

export { ChatSketchModalController };
