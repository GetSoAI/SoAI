/* SoAI - Chat attach browse state widget [frontend/assets/ts/features/attachmodal/browseState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { renderFileBrowserLoadingRowMarkup } from '@core/fileexplorerbrowser/rowMarkup.ts';
import { resolveHTMLElement } from '@core/dom/patching.ts';
import { renderInlineLoadingStatus } from '@core/ui/loadingStatus.ts';

const renderBrowseMessage = (container: HTMLElement, title: string, loading = false): void => {
    const table = container.firstElementChild;
    if (loading && table instanceof HTMLTableElement) {
        const rows = table.tBodies[0];
        if (!rows) throw new Error('Attachment browser requires a results table body');
        const cell = rows.rows[0]?.cells[0];
        if (!cell?.classList.contains('file-explorer-loading-row') || cell.textContent !== title) {
            replaceChildrenFromTrustedHtml({ element: rows, html: renderFileBrowserLoadingRowMarkup(title) });
        }
        return;
    }
    const documentRef = container.ownerDocument;
    const existingHeading = resolveHTMLElement(':scope > .chat-attach-empty-state > .chat-attach-empty-state-title', container);
    const heading = existingHeading ?? documentRef.createElement('strong');
    heading.classList.add('chat-attach-empty-state-title');
    heading.classList.toggle('inline-loading-status', loading);
    renderInlineLoadingStatus(heading, { text: title, loading });
    if (existingHeading) return;
    const state = documentRef.createElement('div');
    state.className = 'chat-attach-empty-state';
    state.append(heading);
    container.replaceChildren(state);
};

const setBrowseFooterButtonState = (button: HTMLButtonElement, active: boolean, enabled: boolean): void => {
    button.hidden = !active;
    button.disabled = !active || !enabled;
    button.setAttribute('aria-disabled', active && enabled ? 'false' : 'true');
};

export { renderBrowseMessage, setBrowseFooterButtonState };
