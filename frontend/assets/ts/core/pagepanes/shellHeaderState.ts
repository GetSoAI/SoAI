/* SoAI - Shell header projection of the pane states its surface depends on [frontend/assets/ts/core/pagepanes/shellHeaderState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';

const HEADER_SCROLLBAR_HOLE_ATTRIBUTE = 'data-header-scrollbar-hole';
const HEADER_PANE_CHROME_ATTRIBUTE = 'data-header-pane-chrome';
const SCROLLBAR_HOLE_PANE = ':scope:not([data-pane-split="true"]) > .page-pane:not([hidden], [data-pane-held="gone"], [data-pane-chrome="true"])[data-pane-scrollbar-hole]';
const CHROME_PANE = ':scope > :is([data-pane-chrome="true"], [data-pane-chrome="leaving"])';
const PLAIN_PANE = ':scope > .page-pane:not([data-pane-chrome="true"], [data-pane-chrome="leaving"], [hidden], [data-pane-held="gone"])';

const resolveShellHeader = (root: HTMLElement): HTMLElement | null => {
    const header = root.parentElement ? dom.resolve(':scope > .header', root.parentElement) : null;
    return header instanceof HTMLElement ? header : null;
};

class PagePaneShellHeaderState {
    readonly #root: HTMLElement;
    readonly #observer = new MutationObserver((records) => {
        if (records.some((record) => record.type === 'childList')) this.#observe();
        this.#project();
    });

    constructor(root: HTMLElement) {
        this.#root = root;
        this.#observe();
        this.#project();
    }

    dispose(): void {
        this.#observer.disconnect();
        const header = resolveShellHeader(this.#root);
        if (header === null) return;
        syncAttributeValue(header, HEADER_SCROLLBAR_HOLE_ATTRIBUTE, null);
        syncAttributeValue(header, HEADER_PANE_CHROME_ATTRIBUTE, null);
    }

    #observe(): void {
        this.#observer.disconnect();
        this.#observer.observe(this.#root, { childList: true, attributeFilter: ['data-pane-split'] });
        for (const pane of dom.resolveAll(':scope > .page-pane', this.#root)) this.#observer.observe(pane, { attributeFilter: ['hidden', 'data-pane-held', 'data-pane-chrome', 'data-pane-scrollbar-hole'] });
    }

    #project(): void {
        const header = resolveShellHeader(this.#root);
        if (header === null) return;
        syncAttributeValue(header, HEADER_SCROLLBAR_HOLE_ATTRIBUTE, dom.resolve(SCROLLBAR_HOLE_PANE, this.#root) ? 'true' : null);
        syncAttributeValue(header, HEADER_PANE_CHROME_ATTRIBUTE, dom.resolve(CHROME_PANE, this.#root) && !dom.resolve(PLAIN_PANE, this.#root) ? 'true' : null);
    }
}

export { PagePaneShellHeaderState, resolveShellHeader };
