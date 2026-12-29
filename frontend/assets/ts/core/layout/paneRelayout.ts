/* SoAI - Synchronous pane relayout signal for container-driven layouts [frontend/assets/ts/core/layout/paneRelayout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const PANE_RELAYOUT_EVENT = 'soai:pane:relayout';
const PAGE_PANE_HEADER_SELECTOR = '.page-header-panel, [data-pane-page-header]';

const isPagePaneHeaderResizing = (element: Element): boolean => element.closest('.page-workspace[data-pane-resizing]') !== null && element.closest(PAGE_PANE_HEADER_SELECTOR) !== null;

const dispatchPaneRelayout = (view: Window | null): void => {
    view?.dispatchEvent(new Event(PANE_RELAYOUT_EVENT));
};

export { PAGE_PANE_HEADER_SELECTOR, PANE_RELAYOUT_EVENT, dispatchPaneRelayout, isPagePaneHeaderResizing };
