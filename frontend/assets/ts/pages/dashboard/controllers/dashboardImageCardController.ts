/* SoAI - Dashboard page image card controller [frontend/assets/ts/pages/dashboard/controllers/dashboardImageCardController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { fetchSystemLimits } from '@core/api/systemLimitsService.ts';
import { dom } from '@core/dom/dom.ts';
import { narrowHTMLElement } from '@core/dom/narrowElement.ts';
import { createUploadSizeError, resolveUploadSizeErrorMessage } from '@core/errors/uploadSizeError.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiHtml } from '@core/security/uiHtml.ts';
import { bindFileInputDrop, isImageFile, renderFileDropArea } from '@core/ui/fileDropArea.ts';
import { updateDashboardControls } from '@pages/dashboard/rendering/titlebar/view.ts';
import { renderSectionButton } from '@core/ui/sectionButton.ts';
import { DASHBOARD_ACTION_IMAGE_DELETE, DASHBOARD_ACTION_IMAGE_TOGGLE_FIT, DASHBOARD_ACTION_IMAGE_UPLOAD } from '@pages/dashboard/actions.ts';
import type { DashboardHost, DashboardTimerControl } from '@core/edition/dashboardContribution.ts';

export type ImageFitMode = 'contain' | 'cover';

interface DashboardImageCardStorage {
    getDashboardImageCard: () => string | null;
    setDashboardImageCard: (value: string | null) => void;
    getDashboardImageCardFit: () => ImageFitMode;
    setDashboardImageCardFit: (value: ImageFitMode) => void;
}

interface DashboardImageCardControllerDependencies {
    host: DashboardHost;
    timers: DashboardTimerControl;
    storage: DashboardImageCardStorage;
    isDestroyed: () => boolean;
}

class DashboardImageCardController {
    readonly #host: DashboardHost;
    readonly #storage: DashboardImageCardStorage;
    readonly #isDestroyed: () => boolean;
    readonly #timers: DashboardTimerControl;
    #unbindDrop: (() => void) | null = null;
    #uploadSeq = 0;

    constructor(dependencies: DashboardImageCardControllerDependencies) {
        this.#host = dependencies.host;
        this.#timers = dependencies.timers;
        this.#storage = dependencies.storage;
        this.#isDestroyed = dependencies.isDestroyed;
    }

    buildControlsMarkup(): TrustedHtml {
        if (!this.#storage.getDashboardImageCard()) {
            return EMPTY_UI_HTML;
        }
        const isContain = this.#storage.getDashboardImageCardFit() === 'contain';
        const fitTitle = isContain ? i18n.t('dashboard.sections.imagecard.fill') : i18n.t('dashboard.sections.imagecard.fit');
        const deleteTitle = i18n.t('dashboard.sections.imagecard.delete');

        const fit = renderSectionButton({ id: 'imagecard-fit', action: DASHBOARD_ACTION_IMAGE_TOGGLE_FIT, label: fitTitle, icon: 'fullscreen' });
        const remove = renderSectionButton({ id: 'imagecard-delete', action: DASHBOARD_ACTION_IMAGE_DELETE, label: deleteTitle, icon: 'close', variant: 'ui-round-button--delete' });
        return uiHtml`${fit}${remove}`;
    }

    triggerUploadDialog(): void {
        const input = this.#host.optionalUI('#imagecard-file-input');
        if (!(input instanceof HTMLInputElement)) {
            return;
        }
        input.click();
    }

    renderSection(): void {
        const content = this.#host.requireUI('dashboard-imagecard-content');
        const contentElement = narrowHTMLElement(content, 'Dashboard image card content');

        this.#unbindDrop?.();
        this.#unbindDrop = null;
        const imageData = this.#storage.getDashboardImageCard();
        const wrapper = this.#host.createElement('div', { className: 'dashboard-imagecard-wrapper' });
        const wrapperElement = narrowHTMLElement(wrapper, 'Dashboard image card wrapper');

        if (imageData) {
            const display = this.#host.createElement('div', { className: 'dashboard-imagecard-display' });
            const displayElement = narrowHTMLElement(display, 'Dashboard image display wrapper');

            const imgElement = this.#host.createElement('img');
            if (!(imgElement instanceof HTMLImageElement)) {
                throw new TypeError('Dashboard image card must render an img element');
            }
            const img = imgElement;
            img.src = imageData;
            const fitMode = this.#storage.getDashboardImageCardFit();
            img.className = fitMode === 'contain' ? 'fit' : 'fill';
            img.alt = i18n.t('dashboard.sections.imagecard.title');
            displayElement.appendChild(img);
            wrapperElement.appendChild(displayElement);
        } else {
            wrapperElement.append(dom.createFragment(renderFileDropArea({ id: 'imagecard-upload-area', className: 'dashboard-imagecard-upload', action: DASHBOARD_ACTION_IMAGE_UPLOAD, title: i18n.t('dashboard.sections.imagecard.upload'), hint: i18n.t('dashboard.sections.imagecard.uploadHint'), icons: ['file-image'], localizeInModal: false })));
            const uploadElement = this.#host.requireHTMLElement('.ui-file-drop-area', wrapperElement);
            const inputElement = this.#host.createElement('input', {
                type: 'file',
                accept: 'image/*',
                className: 'dashboard-imagecard-input',
                id: 'imagecard-file-input',
                'data-action': DASHBOARD_ACTION_IMAGE_UPLOAD
            });
            if (!(inputElement instanceof HTMLInputElement)) {
                throw new TypeError('Dashboard image upload control must be an input element');
            }
            wrapperElement.append(inputElement);
            this.#unbindDrop = bindFileInputDrop(uploadElement, inputElement, this.#timers, () => !this.#isDestroyed(), isImageFile);
        }

        this.#host.replaceElementContent(contentElement, wrapperElement, { escape: false });
        this.#host.flushDOMUpdates();
        this.updateControls();
    }

    updateControls(): void {
        const section = this.#host.requireUI('[data-section-id="imagecard"]');
        const controlsContainer = this.#host.requireUI('.section-controls', section);
        updateDashboardControls(controlsContainer, this.buildControlsMarkup());
    }

    async handleUpload(input: HTMLInputElement): Promise<void> {
        const files = input.files;
        if (!files) {
            return;
        }
        const file = files[0];
        if (!file) {
            return;
        }
        input.value = '';
        const sequence = (this.#uploadSeq += 1);
        let maximumBytes: number;
        try {
            maximumBytes = (await fetchSystemLimits({ fresh: true })).maxFileUploadBytes;
        } catch (error) {
            if (sequence !== this.#uploadSeq || this.#isDestroyed() || isAbortError(error)) return;
            errorHandler.warn('DashboardImageCard', 'Image upload limits could not be loaded', ensureError(error));
            this.#host.notify(i18n.t('dashboard.sections.imagecard.limitsUnavailable'), 'error');
            return;
        }
        if (sequence !== this.#uploadSeq || this.#isDestroyed()) return;
        if (file.size > maximumBytes) {
            this.#host.notify(resolveUploadSizeErrorMessage(createUploadSizeError(maximumBytes, file.name)), 'error');
            return;
        }
        if (!file.type.startsWith('image/')) {
            this.#host.notify(i18n.t('dashboard.sections.imagecard.invalidType'), 'error');
            return;
        }

        const reader = new FileReader();
        reader.onload = (event: ProgressEvent<FileReader>): void => {
            if (sequence !== this.#uploadSeq) {
                return;
            }
            if (this.#isDestroyed()) {
                return;
            }
            const result = event.target?.result ?? null;
            if (typeof result === 'string') {
                this.#storage.setDashboardImageCard(result);
                this.renderSection();
            }
        };
        reader.readAsDataURL(file);
    }

    handleDelete(): void {
        this.#uploadSeq += 1;
        this.#storage.setDashboardImageCard(null);
        this.renderSection();
    }

    handleToggleFit(): void {
        const current = this.#storage.getDashboardImageCardFit();
        this.#storage.setDashboardImageCardFit(current === 'contain' ? 'cover' : 'contain');
        this.renderSection();
    }
}

export { DashboardImageCardController };
export type { DashboardImageCardStorage, DashboardImageCardControllerDependencies };
