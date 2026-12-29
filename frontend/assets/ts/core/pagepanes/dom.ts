/* SoAI - Native workspace slot roots and origin resolution [frontend/assets/ts/core/pagepanes/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PagePaneChrome, PagePaneSlot } from '@core/pagepanes/contracts.ts';
import type { PagePaneWorkspace } from '@core/pagepanes/workspaceContracts.ts';
import { createDeferred } from '@core/runtime/deferred.ts';
import { createAbortError, throwIfAborted } from '@core/errors/abort.ts';
import type { RoutePane } from '@core/routing/router/RoutePane.ts';
import { setPageContentReady } from '@core/layout/pageContentInteractivity.ts';
import { dom } from '@core/dom/dom.ts';
import { createDynamicStyleScope } from '@core/dom/dynamicStyles.ts';
import { i18n } from '@core/i18n/index.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { PAGE_PANE_CLOSE } from '@core/pagepanes/actions.ts';

const createPagePaneChrome = (documentRef: Document, paneId: string): PagePaneChrome => {
    const root = documentRef.createElement('div');
    root.className = 'page-pane-chrome';
    root.setAttribute('role', 'group');
    const surface = documentRef.createElement('div');
    surface.className = 'page-pane-chrome__surface';
    const title = documentRef.createElement('span');
    title.className = 'visually-hidden';
    title.id = `page-pane-${paneId}-title`;
    const controls = documentRef.createElement('div');
    controls.className = 'page-pane-chrome__controls u-hidden';
    controls.setAttribute('data-presence', '');
    controls.setAttribute('data-presence-atomic', '');
    const close = documentRef.createElement('button');
    close.type = 'button';
    close.className = 'ui-round-button ui-round-button--inline ui-round-button--modal-close';
    close.setAttribute('aria-label', i18n.t('common.close'));
    setTooltipText(close, i18n.t('common.close'));
    close.dataset['action'] = PAGE_PANE_CLOSE;
    close.dataset['pagePaneId'] = paneId;
    dom.setHTML(close, renderIconSlot(getIconSync('close')), { escape: false });
    controls.append(close);
    root.append(surface, title, controls);
    return { root, title, controls, close };
};

const createPagePaneSlot = (pane: RoutePane, documentRef: Document, state: PagePaneSlot['state']): PagePaneSlot => {
    const root = documentRef.createElement('div');
    root.className = 'page-pane';
    root.tabIndex = -1;
    root.hidden = true;
    root.dataset['pagePaneId'] = pane.id;
    root.dataset['paneFocused'] = 'false';
    setPageContentReady(root, state !== 'opening');
    const chrome = createPagePaneChrome(documentRef, pane.id);
    const outlet = documentRef.createElement('div');
    outlet.className = 'page-pane-outlet';
    root.append(chrome.root, outlet);
    return { pane, root, chrome, outlet, releaseStyles: createDynamicStyleScope(root), focusOrdinal: 0, parkedOrdinal: 0, state, admitted: true };
};

const findPagePaneSlot = (element: Element, container: HTMLElement | null, slots: ReadonlyMap<string, PagePaneSlot>): PagePaneSlot | null => {
    const root = element.closest('.page-pane[data-page-pane-id]');
    if (!root || root.parentElement !== container) return null;
    const slot = slots.get(root.getAttribute('data-page-pane-id') ?? '');
    return slot?.root === root ? slot : null;
};

const requirePagePaneSlot = (pane: RoutePane, slots: ReadonlyMap<string, PagePaneSlot>): PagePaneSlot => {
    const slot = slots.get(pane.id);
    if (!slot || slot.pane !== pane) throw new Error('Pane requires its allocated workspace identity');
    return slot;
};

const allocatePagePaneSlot = (pane: RoutePane, after: RoutePane | null, slots: Map<string, PagePaneSlot>, documentRef: Document): PagePaneSlot => {
    if (after) requirePagePaneSlot(after, slots);
    if (slots.has(pane.id) || slots.size >= 3) throw new Error('Workspace pane allocation exceeds its identity or slot budget');
    const slot = createPagePaneSlot(pane, documentRef, 'opening');
    const entries = [...slots.entries()];
    slots.clear();
    if (after === null) slots.set(pane.id, slot);
    for (const [identity, existing] of entries) {
        slots.set(identity, existing);
        if (existing.pane === after) slots.set(pane.id, slot);
    }
    return slot;
};

const insertPagePaneRoot = (slot: PagePaneSlot, container: HTMLElement, slots: ReadonlyMap<string, PagePaneSlot>): void => {
    const ordered = [...slots.values()];
    const index = ordered.indexOf(slot);
    if (index < 0) throw new Error('Workspace root placement requires its allocated slot');
    const following = ordered.slice(index + 1).find((candidate) => candidate.root.parentElement === container);
    container.insertBefore(slot.root, following?.root ?? null);
};

const waitForPagePaneInsertion = (workspace: Pick<PagePaneWorkspace, 'getPanes' | 'getPaneSlot' | 'subscribeLayout'>, pane: RoutePane, signal: AbortSignal): Promise<void> => {
    throwIfAborted(signal);
    const slot = workspace.getPaneSlot(pane);
    if (slot.root.isConnected) return Promise.resolve();
    const completion = createDeferred<void>();
    const finish = (error: Error | null): void => {
        release();
        signal.removeEventListener('abort', aborted);
        if (error) completion.reject(error);
        else completion.resolve();
    };
    const aborted = (): void => finish(createAbortError('Pane insertion wait cancelled'));
    const check = (): void => {
        if (!workspace.getPanes().includes(pane)) finish(createAbortError('Pane insertion lost its allocated owner'));
        else if (slot.root.isConnected) finish(null);
    };
    const release = workspace.subscribeLayout(check);
    signal.addEventListener('abort', aborted, { once: true });
    if (signal.aborted) aborted();
    else check();
    return completion.promise;
};

const getFocusedPageContent = (container: Element): Element | null => (container.classList.contains('page-workspace') ? dom.resolve(':scope > .page-pane[data-pane-focused="true"] > .page-pane-outlet', container) : container);

export { createPagePaneSlot, allocatePagePaneSlot, findPagePaneSlot, requirePagePaneSlot, insertPagePaneRoot, waitForPagePaneInsertion, getFocusedPageContent };
