/* SoAI - Studio mask dialog definition [frontend/assets/ts/pages/studio/modals/maskModal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderDrawingHistoryButtons, renderDrawingToolButtons } from '@core/drawing/editorMarkup.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderModalFooterActionButton, renderModalFooterCloseButton } from '@core/modals/footerButtons.ts';
import { MODAL_HEADER_CLOSE_SELECTOR } from '@core/modals/headerButtons.ts';
import type { ModalDefinition } from '@core/modals/modalPresenter.ts';
import { renderModalBody, renderSplitModalFooter, renderStandardModalHeader } from '@core/modals/scaffold.ts';
import { createModalElement } from '@core/modals/scaffoldDom.ts';
import { renderLabelAttributes } from '@core/security/public.ts';
import { uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { iconSlot } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { DRAWING_ACTIONS } from '@core/drawing/editorActions.ts';

const STUDIO_MASK_MODAL = 'studio-mask-modal';
const MASK_ACTIONS = Object.freeze({
    pan: 'studio-mask:pan',
    zoomIn: 'studio-mask:zoom-in',
    zoomOut: 'studio-mask:zoom-out',
    fit: 'studio-mask:fit',
    toggle: 'studio-mask:toggle',
    invert: 'studio-mask:invert',
    upload: 'studio-mask:upload',
    addArea: 'studio-mask:add-area',
    removeArea: 'studio-mask:remove-area'
});

type MaskAction = keyof typeof MASK_ACTIONS;

const maskButton = (type: MaskAction, label: string, icon?: IconName): ReturnType<typeof uiHtml> => {
    const action = MASK_ACTIONS[type];
    const id = modalUiId(STUDIO_MASK_MODAL, action.slice('studio-mask:'.length));
    const pressed = type === 'pan' ? 'false' : type === 'toggle' ? 'true' : null;
    const className = icon === undefined ? 'ui-button ui-button--sm ui-variant-neutral' : pressed === null ? 'ui-icon-button ui-variant-neutral' : 'ui-icon-button drawing-tool';
    return uiHtml`<button type="button" class="${uiAttr(className)}" id="${uiAttr(id)}" data-action="${action}" ${uiAttributes({ 'aria-pressed': pressed, 'data-modal-localize': icon === undefined ? 'text' : null })} ${renderLabelAttributes(label)}>${icon === undefined ? label : iconSlot(icon)}</button>`;
};

const areaField = (field: string, label: string, minimum: number): ReturnType<typeof uiHtml> => uiHtml`<label><span data-modal-localize="text">${label}</span><input class="form-input" type="number" step="1" inputmode="numeric" min="${String(minimum)}" data-mask-area="${uiAttr(field)}" required></label>`;

const studioMaskDefinition: ModalDefinition = {
    id: STUDIO_MASK_MODAL,
    layout: 'xl',
    initialFocusSelector: MODAL_HEADER_CLOSE_SELECTOR,
    createElement: () => {
        return createModalElement({
            id: STUDIO_MASK_MODAL,
            rootAttributes: { 'data-page-scope': 'studio' },
            header: renderStandardModalHeader({ modalId: STUDIO_MASK_MODAL, title: i18n.t('studio.references.paintMask'), description: i18n.t('studio.references.helpMask'), closeLabel: i18n.t('common.close') }),
            body: renderModalBody(
                uiHtml`<div class="studio-mask-workbench">
                    <div class="studio-mask-toolbar">
                        <div class="drawing-toolbar__group" role="group" aria-label="${uiAttr(i18n.t('chat.sketch.toolsLabel'))}" data-modal-localize="aria-label">
                            ${renderDrawingToolButtons(STUDIO_MASK_MODAL, 'brush', ['brush', 'eraser'])}
                            ${maskButton('pan', i18n.t('drawing.pan'), 'modal-expand')}
                            <div class="drawing-toolbar__group drawing-size studio-mask-size"><input class="ui-range drawing-size-input" type="range" min="4" max="96" value="24" ${renderLabelAttributes(i18n.t('chat.sketch.size'))}></div>
                        </div>
                        <div class="drawing-toolbar__group">
                            ${maskButton('zoomOut', i18n.t('studio.mask.zoomOut'), 'minus')}
                            ${maskButton('fit', i18n.t('dashboard.sections.imagecard.fit'))}
                            ${maskButton('zoomIn', i18n.t('studio.mask.zoomIn'), 'add')}
                        </div>
                        <div class="drawing-toolbar__group">
                            ${maskButton('toggle', i18n.t('studio.mask.hide'), 'eye-open')}
                            ${maskButton('invert', i18n.t('studio.mask.invert'), 'replace')}
                            ${maskButton('upload', i18n.t('studio.mask.upload'), 'file-image')}
                        </div>
                        <div class="drawing-toolbar__group drawing-toolbar__history">
                            ${renderDrawingHistoryButtons(STUDIO_MASK_MODAL, true)}
                        </div>
                    </div>
                    <div class="studio-mask-viewport">
                        <div class="studio-mask-layer">
                            <img class="studio-mask-image" alt="" draggable="false">
                            <canvas class="studio-mask-canvas" role="img" aria-label="${uiAttr(i18n.t('studio.references.paintMask'))}" data-modal-localize="aria-label"></canvas>
                        </div>
                    </div>
                    <div class="studio-mask-area">
                        ${areaField('x', 'X', 0)}${areaField('y', 'Y', 0)}
                        ${areaField('width', i18n.t('studio.size.width'), 1)}${areaField('height', i18n.t('studio.size.height'), 1)}
                        ${maskButton('addArea', i18n.t('studio.mask.addArea'))}
                        ${maskButton('removeArea', i18n.t('studio.mask.removeArea'))}
                    </div>
                    <p class="form-help studio-mask-status" role="status"></p>
                </div>`,
                { className: 'u-flex u-flex-col' }
            ),
            footer: renderSplitModalFooter({
                left: renderModalFooterCloseButton({ modalId: STUDIO_MASK_MODAL, text: i18n.t('common.cancel') }),
                right: renderModalFooterActionButton({ text: i18n.t('common.save'), variant: 'accent', id: modalUiId(STUDIO_MASK_MODAL, 'save'), action: DRAWING_ACTIONS.SAVE, disabled: true })
            })
        });
    }
};

export { MASK_ACTIONS, STUDIO_MASK_MODAL, studioMaskDefinition };
