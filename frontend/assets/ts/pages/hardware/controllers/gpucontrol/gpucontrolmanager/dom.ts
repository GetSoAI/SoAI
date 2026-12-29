/* SoAI - Hardware page GPU control manager DOM contracts [frontend/assets/ts/pages/hardware/controllers/gpucontrol/gpucontrolmanager/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { applyLoadingState } from '@core/loadingState.ts';
import { i18n } from '@core/i18n/index.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { createHtmlFragment } from '@core/dom/html.ts';

export const resolveGpuControlPanel = (container: HTMLElement, index: string): HTMLElement | null => {
    for (const element of dom.resolveAll('.gpu-control-panel', container)) {
        if (element instanceof HTMLElement && element.dataset['gpuIndex'] === index) {
            return element;
        }
    }
    return null;
};

export const getDataAttribute = (element: Element, attr: string): string | null => element.getAttribute(`data-${attr}`);

export const setDataAttribute = (element: Element, attr: string, value: string): void => {
    element.setAttribute(`data-${attr}`, value);
};

export const createElementFromMarkup = (document: Document, markup: string): Element => {
    const fragment = createHtmlFragment({ documentRef: document, html: markup, context: document });
    const element = fragment.firstElementChild;
    if (!element) {
        throw new Error('GPU controls markup did not produce an element');
    }
    return element;
};

const resolveGpuControlsSection = (root: Element): HTMLElement | null => {
    const section = dom.resolve('#gpu-control-section', root);
    return section instanceof HTMLElement ? section : null;
};

const resolveGpuControlsContainer = (root: Element): HTMLElement | null => {
    const container = dom.resolve('#gpu-controls-container', root);
    return container instanceof HTMLElement ? container : null;
};

export const syncGpuControlsPanelVisibility = (root: Element, visible: boolean): void => {
    const section = resolveGpuControlsSection(root);
    if (section) {
        section.classList.toggle('u-hidden', !visible);
    }
};

export const clearGpuControlsPanel = (root: Element): void => {
    const section = resolveGpuControlsSection(root);
    if (section) applyLoadingState(section, false);
    const container = resolveGpuControlsContainer(root);
    if (container) {
        container.replaceChildren();
    }
};

export const syncGpuControlsLoading = (root: Element, loading: boolean, interactive: boolean): void => {
    const section = resolveGpuControlsSection(root);
    const container = resolveGpuControlsContainer(root);
    if (!section || !container) return;
    applyLoadingState(section, loading, i18n.t('hardware.cards.gpu.loading'));
    dom.resolve('.loading-container', section)?.classList.add('u-absolute-inset');
    container.inert = !interactive;
    if (interactive || !loading) return;
    for (const control of dom.resolveAll('button, input, select, textarea', container)) {
        if (control instanceof HTMLButtonElement || control instanceof HTMLInputElement || control instanceof HTMLSelectElement || control instanceof HTMLTextAreaElement) setControlDisabledState(control, true);
    }
};
