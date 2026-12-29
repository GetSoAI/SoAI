/* SoAI - Easter egg modal definition [frontend/assets/ts/features/about/modals/easterEggModal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveAssetPath } from '@core/assetPaths.ts';
import { getBranding } from '@core/branding/public.ts';
import { dom } from '@core/dom/dom.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderModalFooterCloseButton } from '@core/modals/footerButtons.ts';
import { requireModalPresenter, type ModalDefinition } from '@core/modals/modalPresenter.ts';
import type { ModalCreationOptions } from '@core/modals/types.ts';
import { createModalElement } from '@core/modals/scaffoldDom.ts';
import { renderModalBody, renderModalFooter, renderStandardModalHeader } from '@core/modals/scaffold.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { mountRun } from '@features/about/neonrun/run.ts';

const EASTER_EGG_MODAL_ID = 'about-easter-egg-modal';

const easterEggModalDefinition: ModalDefinition = {
    id: EASTER_EGG_MODAL_ID,
    layout: 'xl',
    initialFocusSelector: '.easter-egg-scene',
    createElement: (_options: ModalCreationOptions): HTMLElement => {
        const modalId = EASTER_EGG_MODAL_ID;
        const closeLabel = i18n.t('about.easterEgg.close');
        const title = i18n.t('about.easterEgg.title');
        const labelId = modalUiId(modalId, 'race-label');
        const header = renderStandardModalHeader({
            modalId,
            title,
            description: '',
            closeLabel,
            closeAttributes: { 'data-action': 'close' }
        });
        const body = renderModalBody(
            uiHtml`<section class="easter-egg-scene" dir="ltr" tabindex="0" role="region" aria-label="${uiAttr(title)}" data-tooltip="" data-modal-localize="aria-label">
                <canvas class="neon-city" aria-hidden="true"></canvas>
                <canvas class="neon-road" aria-hidden="true"></canvas>
                <span class="neon-car" aria-hidden="true">
                    <img class="neon-body" src="${uiAttr(resolveAssetPath('img/about/neon-car.svg'))}" alt="">
                    <img class="neon-plate" data-logo-variant="standard" alt="">
                    <span class="neon-night-plate">M · 01</span>
                    <canvas class="neon-lights"></canvas>
                </span>
                <div class="neon-dash">
                    <span class="neon-meter"><b></b> <span></span></span>
                    <span class="neon-course"><i></i></span>
                    <span class="neon-targets" aria-label="${uiAttr(i18n.t('about.easterEgg.gates'))}" data-modal-localize="aria-label"></span>
                    <time></time>
                    <button class="neon-pause" type="button" aria-label="${uiAttr(i18n.t('about.easterEgg.pause'))}" data-modal-localize="aria-label" data-tooltip="">Ⅱ</button>
                </div>
                <div class="neon-drive">
                    <button type="button" data-drive="left" aria-label="${uiAttr(i18n.t('about.easterEgg.left'))}" data-modal-localize="aria-label" data-tooltip="">❮</button>
                    <button type="button" data-drive="right" aria-label="${uiAttr(i18n.t('about.easterEgg.right'))}" data-modal-localize="aria-label" data-tooltip="">❯</button>
                    <button type="button" data-drive="brake" aria-label="${uiAttr(i18n.t('about.easterEgg.brake'))}" data-modal-localize="aria-label" data-tooltip="">▼</button>
                    <button type="button" data-drive="gas" aria-label="${uiAttr(i18n.t('about.easterEgg.accelerate'))}" data-modal-localize="aria-label" data-tooltip="">▲</button>
                </div>
                <div class="neon-start" dir="auto">
                    <button type="button" class="neon-go" aria-labelledby="${uiAttr(labelId)}" data-tooltip=""><span id="${uiAttr(labelId)}"></span></button>
                    <span class="neon-guide"></span>
                </div>
                <div class="neon-reward">
                    <span class="neon-badge">
                        <i aria-hidden="true"></i>
                        <span class="neon-wordmark"><img class="neon-logo" data-logo-type="ui" data-logo-variant="standard" alt="${uiAttr(i18n.t('about.logoAlt'))}"><img class="neon-logo" data-logo-type="ui" data-logo-variant="standard" alt=""></span>
                    </span>
                    <button type="button" class="neon-portal" aria-label="${uiAttr(i18n.t('about.easterEgg.enter'))}" data-modal-localize="aria-label" data-tooltip="" hidden></button>
                </div>
                <div class="neon-passage" aria-hidden="true">
                    <div class="neon-aperture"></div>
                    <div class="neon-title" data-modal-localize="text">${uiText(i18n.t('about.easterEgg.midnight'))}<span data-modal-localize="text">${uiText(i18n.t('about.easterEgg.protocol'))}</span></div>
                </div>
            </section>`,
            { className: 'modal-body--no-padding modal-body--relative' }
        );
        const footer = renderModalFooter(renderModalFooterCloseButton({ modalId, text: closeLabel }));
        const element = createModalElement({
            id: modalId,
            contentClassName: 'easter-egg-content',
            rootAttributes: { 'data-page-scope': 'about' },
            header,
            body,
            footer
        });
        const branding = getBranding();
        for (const image of dom.resolveAll('.neon-logo', element)) branding.updateLogoElement(image, 'ui');
        const plate = dom.resolve('.neon-plate', element);
        if (!(plate instanceof HTMLImageElement)) throw new Error('Neon Run plate missing');
        branding.updateLogoElement(plate, 'ui', 'dark');
        return element;
    }
};

const ABOUT_MODAL_DEFINITIONS: readonly ModalDefinition[] = Object.freeze([easterEggModalDefinition]);

export { ABOUT_MODAL_DEFINITIONS };

export function openNeonRun(owner: PresentationOwner): void {
    const presenter = requireModalPresenter();
    if (presenter.isOpen(EASTER_EGG_MODAL_ID)) return;
    presenter.open(EASTER_EGG_MODAL_ID, { owner });
    const ownership = presenter.getOwnership(EASTER_EGG_MODAL_ID);
    if (!ownership) throw new Error('Neon Run modal ownership missing');
    try {
        mountRun(presenter.requireElement(EASTER_EGG_MODAL_ID), ownership.signal);
    } catch (error) {
        presenter.close(EASTER_EGG_MODAL_ID, { force: true });
        throw ensureError(error);
    }
}
