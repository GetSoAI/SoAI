/* SoAI - Shared page outlet section interactivity and entry glass state [frontend/assets/ts/core/pageoutlet/sectionInteractivity.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { getMutationObserverCtor } from '@core/environment/public.ts';
import { PAGE_CONTENT_READY, PAGE_HANDOFF_PRESENTATION_ATTRIBUTE, PAGE_TRANSITIONING_IN } from '@core/pageTransitions.ts';
import { setPageContentReady } from '@core/layout/pageContentInteractivity.ts';

const ENTERING_SECTION = `:scope > :is(.${PAGE_CONTENT_READY}.${PAGE_TRANSITIONING_IN}, [${PAGE_HANDOFF_PRESENTATION_ATTRIBUTE}="committed"])`;
const GLASS_SECTION = ':is(.dashboard-container, .automation-container, .studio-container, .search-container--landing)';
const GLASS_SURFACE = '[data-page-transition-surface="true"]:is(.page-content-area--collections, .page-content-area--analytics, .page-content-area--sections, .settings-content, .help-content, .file-explorer-content)';
const ENTERING_GLASS = `${ENTERING_SECTION}${GLASS_SECTION}, ${ENTERING_SECTION} > ${GLASS_SURFACE}`;

const isPageSection = (node: Node): node is Element => node instanceof Element && node.hasAttribute('data-section');

const syncSectionInteractivity = (section: Element): void => {
    const interactive = section.classList.contains(PAGE_CONTENT_READY);
    setPageContentReady(section, interactive);
};

const syncEntryGlass = (container: HTMLElement): void => {
    syncAttributeValue(container, 'data-page-entry-glass', dom.resolve(ENTERING_GLASS, container) ? 'true' : null);
};

const trackSection = (observer: MutationObserver, node: Node): void => {
    if (!isPageSection(node)) {
        return;
    }
    syncSectionInteractivity(node);
    observer.observe(node, { attributes: true, attributeFilter: ['class', PAGE_HANDOFF_PRESENTATION_ATTRIBUTE] });
};

const observePageSectionInteractivity = (container: HTMLElement): (() => void) => {
    const MutationObserverConstructor = getMutationObserverCtor();
    let observer: MutationObserver;
    observer = new MutationObserverConstructor((records) => {
        for (const record of records) {
            if (record.type === 'childList') {
                record.addedNodes.forEach((node) => trackSection(observer, node));
            } else if (record.attributeName === 'class' && record.target.parentNode === container && isPageSection(record.target)) {
                syncSectionInteractivity(record.target);
            }
        }
        syncEntryGlass(container);
    });
    observer.observe(container, { childList: true });
    container.childNodes.forEach((node) => trackSection(observer, node));
    syncEntryGlass(container);
    return () => observer.disconnect();
};

export { observePageSectionInteractivity };
