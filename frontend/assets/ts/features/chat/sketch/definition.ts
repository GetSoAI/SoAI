/* SoAI - Frontend chat sketch modal definition [frontend/assets/ts/features/chat/sketch/definition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderModalFooterActionButton, renderModalFooterCloseButton } from '@core/modals/footerButtons.ts';
import type { ModalDefinition } from '@core/modals/modalPresenter.ts';
import { renderModalBody, renderSplitModalFooter, renderStandardModalHeader } from '@core/modals/scaffold.ts';
import { createModalElement } from '@core/modals/scaffoldDom.ts';
import { modalUiId, modalUiSelector } from '@core/modals/uiIds.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { CHAT_SKETCH_MODAL_ID } from '@features/chat/modals/constants.ts';
import { DRAWING_ACTIONS } from '@core/drawing/editorActions.ts';
import { DRAWING_DEFAULT_TOOL } from '@core/drawing/drawingCatalog.ts';
import { renderDrawingToolbar } from '@core/drawing/editorMarkup.ts';
import { CHAT_SKETCH_CANVAS_HEIGHT, CHAT_SKETCH_CANVAS_WIDTH } from '@features/chat/sketch/sheet.ts';

const CHAT_SKETCH_ICON_OPTIONS = Object.freeze({ size: 18, strokeWidth: 1.5 });

const renderWorkbench = (modalId: string): TrustedHtml => uiHtml`
        <div class="chat-sketch-workbench">
            ${renderDrawingToolbar(modalId)}
            <div id="${uiAttr(modalUiId(modalId, 'stage'))}" class="chat-sketch-stage">
                <div class="chat-sketch-frame">
                    <canvas id="${uiAttr(modalUiId(modalId, 'canvas'))}" class="chat-sketch-canvas drawing-canvas" width="${uiAttr(String(CHAT_SKETCH_CANVAS_WIDTH))}" height="${uiAttr(String(CHAT_SKETCH_CANVAS_HEIGHT))}" role="img" aria-label="${uiAttr(i18n.t('chat.sketch.canvasLabel'))}" data-modal-localize="aria-label"></canvas>
                    <button type="button" id="${uiAttr(modalUiId(modalId, 'resize'))}" class="chat-sketch-resize" ${renderLabelAttributes(i18n.t('chat.sketch.resize'))}>${getIconSync('resize-corner', CHAT_SKETCH_ICON_OPTIONS)}</button>
                </div>
            </div>
        </div>
    `;

const CHAT_SKETCH_MODAL_DEFINITION: ModalDefinition = Object.freeze({
    id: CHAT_SKETCH_MODAL_ID,
    layout: 'xl',
    initialFocusSelector: modalUiSelector(CHAT_SKETCH_MODAL_ID, `tool-${DRAWING_DEFAULT_TOOL}`),
    createElement: (): HTMLElement => {
        const modalId = CHAT_SKETCH_MODAL_ID;
        const closeLabel = i18n.t('common.close');
        const header = renderStandardModalHeader({ modalId, title: i18n.t('chat.sketch.title'), description: i18n.t('chat.sketch.description'), closeLabel });
        const body = renderModalBody(renderWorkbench(modalId), { className: 'chat-sketch-modal-body' });
        const footer = renderSplitModalFooter({
            left: renderModalFooterCloseButton({ modalId, id: modalUiId(modalId, 'close'), text: closeLabel }),
            right: joinUiHtml([renderModalFooterActionButton({ id: modalUiId(modalId, 'clear'), action: DRAWING_ACTIONS.CLEAR, text: i18n.t('chat.sketch.clear'), variant: 'danger', disabled: true }), renderModalFooterActionButton({ id: modalUiId(modalId, 'attach'), action: DRAWING_ACTIONS.SAVE, text: i18n.t('chat.sketch.attach'), variant: 'success', disabled: true })])
        });
        return createModalElement({ id: modalId, rootAttributes: { 'data-page-scope': 'chat' }, header, body, footer });
    }
});

export { CHAT_SKETCH_MODAL_DEFINITION };
