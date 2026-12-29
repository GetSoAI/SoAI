/* SoAI - Studio page DOM resolution [frontend/assets/ts/pages/studio/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { syncAttribute } from '@core/dom/patching.ts';
import { requireButtonElement, requireInputElement } from '@core/dom/typedElements.ts';
import { getBusyDisabledToken } from '@core/ui/controls/busyDisabledState.ts';
import type { StudioUiRefs } from '@pages/studio/types.ts';

interface StudioDomHost {
    requireHTMLElement: (selector: string, context?: Element) => HTMLElement;
}

const ref = (host: StudioDomHost, root: HTMLElement, name: string): HTMLElement => host.requireHTMLElement(`[data-studio-ref="${name}"]`, root);

const requireStudioUi = (host: StudioDomHost): StudioUiRefs => {
    const section = host.requireHTMLElement('.studio-container[data-section="studio"]');
    const searchHost = ref(host, section, 'search-field');
    return {
        section,
        searchHost,
        searchField: host.requireHTMLElement('.searchbar-container', searchHost),
        searchInput: requireInputElement(host, '#studio-history-search', 'Studio history search', searchHost),
        composerTitle: ref(host, section, 'composer-title'),
        clearComposer: requireButtonElement(host, '[data-studio-ref="clear-composer"]', 'Studio Clear button', section),
        composerScroll: ref(host, section, 'composer-scroll'),
        fields: ref(host, section, 'fields'),
        resultsHeader: ref(host, section, 'results-header'),
        generateBar: ref(host, section, 'generate-bar'),
        bar: ref(host, section, 'bar'),
        viewResults: requireButtonElement(host, '[data-studio-ref="view-results"]', 'Studio Results button', section),
        generateReason: ref(host, section, 'generate-reason'),
        activityLine: ref(host, section, 'activity-line'),
        historyTools: ref(host, section, 'history-tools'),
        configurationToggle: requireButtonElement(host, '[data-studio-ref="configuration-toggle"]', 'Studio configuration button', section),
        jobMenu: ref(host, section, 'job-menu'),
        historyFilters: ref(host, section, 'history-filters'),
        stageScroll: ref(host, section, 'stage-scroll'),
        panelResults: ref(host, section, 'panel-results'),
        panelHistory: ref(host, section, 'panel-history'),
        panelTasks: ref(host, section, 'panel-tasks'),
        restoreHost: ref(host, section, 'restore-host'),
        restoreLoading: ref(host, section, 'restore-loading'),
        stage: ref(host, section, 'stage'),
        history: ref(host, section, 'history'),
        tasks: ref(host, section, 'tasks'),
        stageCount: ref(host, section, 'stage-count'),
        historyCount: ref(host, section, 'history-count'),
        tasksCount: ref(host, section, 'tasks-count'),
        live: ref(host, section, 'live')
    };
};

const requireStudioChild = <T extends Element>(root: Element, selector: string, type: { new (): T; prototype: T }): T => {
    const element = dom.resolve(selector, root);
    if (!(element instanceof type)) throw new TypeError(`Studio requires ${selector}`);
    return element;
};

const optionalStudioChild = <T extends Element>(root: Element, selector: string, type: { new (): T; prototype: T }): T | null => {
    const element = dom.resolve(selector, root);
    return element instanceof type ? element : null;
};

const studioRef = (root: Element, name: string): HTMLElement | null => optionalStudioChild(root, `[data-studio-ref="${name}"]`, HTMLElement);

const syncStudioControlDisabled = (existing: HTMLElement, incoming: HTMLElement): boolean => {
    if (!(existing instanceof HTMLButtonElement) || !(incoming instanceof HTMLButtonElement) || getBusyDisabledToken(existing) !== null) return false;
    const disabledChanged = existing.disabled !== incoming.disabled;
    if (disabledChanged) existing.disabled = incoming.disabled;
    return syncAttribute({ target: existing, source: incoming, name: 'aria-description' }) || disabledChanged;
};

export { requireStudioUi, optionalStudioChild, requireStudioChild, studioRef, syncStudioControlDisabled };
