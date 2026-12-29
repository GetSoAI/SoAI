/* SoAI - Shared file explorer browser folder picker modal DOM [frontend/assets/ts/core/fileexplorerbrowser/folderPickerModalDom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { optionalRootButton, requireRootButton, requireRootHTMLElement, requireRootInput } from '@core/dom/typedElementResolver.ts';
import { i18n } from '@core/i18n/index.ts';
import { createModalElement } from '@core/modals/scaffoldDom.ts';
import { renderModalBody, renderModalFooter, renderStandardModalHeader } from '@core/modals/scaffold.ts';
import type { ModalDefinition } from '@core/modals/modalPresenter.ts';
import type { ModalCreationOptions } from '@core/modals/types.ts';
import { modalUiId, modalUiSelector } from '@core/modals/uiIds.ts';
import { EMPTY_UI_HTML, uiAttr, uiHtml } from '@core/security/uiHtml.ts';

const FOLDER_PICKER_MODAL_ID = 'folder-picker-modal';

type FolderPickerModalElements = {
    root: HTMLElement;
    message: HTMLElement;
    breadcrumb: HTMLElement;
    pathInput: HTMLInputElement;
    pathSaveButton: HTMLButtonElement;
    previousButton: HTMLButtonElement;
    nextButton: HTMLButtonElement;
    upButton: HTMLButtonElement;
    homeButton: HTMLButtonElement;
    refreshButton: HTMLButtonElement;
    searchInput: HTMLInputElement;
    feedback: HTMLElement;
    rootSelect: HTMLSelectElement | null;
    sortShell: HTMLElement;
    sortSelect: HTMLSelectElement;
    viewModeButton: HTMLButtonElement;
    table: HTMLTableElement;
    rowsBody: HTMLTableSectionElement;
    resultBadge: HTMLElement;
    resultCount: HTMLElement;
    listingStatus: HTMLElement;
    cancelButton: HTMLButtonElement;
    confirmButton: HTMLButtonElement | null;
    resetButton: HTMLButtonElement | null;
};

type FolderPickerModalScaffoldElements = Readonly<{
    titleElement: HTMLElement;
    bodySlot: HTMLElement;
    footerSlot: HTMLElement;
}>;

const folderPickerModalDefinition: ModalDefinition = {
    id: FOLDER_PICKER_MODAL_ID,
    layout: 'xl',
    initialFocusSelector: modalUiSelector(FOLDER_PICKER_MODAL_ID, 'search'),
    createElement: (_options: ModalCreationOptions): HTMLElement => {
        const modalId = FOLDER_PICKER_MODAL_ID;
        const header = renderStandardModalHeader({ modalId, title: '', description: i18n.t('common.modalDescriptions.folderPicker'), titleId: modalUiId(modalId, 'title'), closeLabel: i18n.t('common.close') });
        const body = renderModalBody(uiHtml`<div id="${uiAttr(modalUiId(modalId, 'body-slot'))}" class="folder-picker-body-slot"></div>`);
        const footer = renderModalFooter(EMPTY_UI_HTML, { layout: 'split', attributes: { id: modalUiId(modalId, 'footer-slot') } });
        return createModalElement({
            id: modalId,
            contentClassName: modalId,
            header,
            body,
            footer,
            rootAttributes: { 'data-page-scope': 'fileExplorer' }
        });
    }
};

const resolveFolderPickerModalScaffoldElements = (modal: HTMLElement): FolderPickerModalScaffoldElements => {
    const modalId = FOLDER_PICKER_MODAL_ID;
    return Object.freeze({
        titleElement: requireRootHTMLElement(modal, modalUiSelector(modalId, 'title'), 'Folder picker title'),
        bodySlot: requireRootHTMLElement(modal, modalUiSelector(modalId, 'body-slot'), 'Folder picker body'),
        footerSlot: requireRootHTMLElement(modal, modalUiSelector(modalId, 'footer-slot'), 'Folder picker footer')
    });
};

const resolveFolderPickerModalElements = (modal: HTMLElement): FolderPickerModalElements => {
    const modalId = FOLDER_PICKER_MODAL_ID;
    const selector = (token: string): string => modalUiSelector(modalId, token);
    const element = (token: string): HTMLElement => requireRootHTMLElement(modal, selector(token), `Folder picker ${token}`);
    const button = (token: string): HTMLButtonElement => requireRootButton(modal, selector(token), `Folder picker ${token}`);
    const sortSelect = element('sort');
    const table = element('table');
    const rowsBody = element('rows');
    const rootSelect = dom.resolve(selector('root'), modal);
    if (!(sortSelect instanceof HTMLSelectElement) || !(table instanceof HTMLTableElement) || !(rowsBody instanceof HTMLTableSectionElement) || (rootSelect !== null && !(rootSelect instanceof HTMLSelectElement))) {
        throw new Error('Folder picker modal failed to initialize required elements');
    }
    return {
        root: element('browser'),
        message: element('message'),
        breadcrumb: element('current-path'),
        pathInput: requireRootInput(modal, selector('current-path-input'), 'Folder picker path input'),
        pathSaveButton: requireRootButton(modal, '.file-explorer-address-bar__save', 'Folder picker path save'),
        previousButton: button('navigate-previous'),
        nextButton: button('navigate-next'),
        upButton: button('navigate-up'),
        homeButton: button('navigate-home'),
        refreshButton: button('refresh'),
        searchInput: requireRootInput(modal, selector('search'), 'Folder picker search input'),
        feedback: element('feedback'),
        rootSelect,
        sortShell: requireRootHTMLElement(modal, '.folder-picker-sort-shell', 'Folder picker sort shell'),
        sortSelect,
        viewModeButton: button('view-mode'),
        table,
        rowsBody,
        resultBadge: element('result-badge'),
        resultCount: element('result-count'),
        listingStatus: element('listing-status'),
        cancelButton: button('cancel'),
        confirmButton: optionalRootButton(modal, selector('confirm'), 'Folder picker confirm'),
        resetButton: optionalRootButton(modal, selector('reset'), 'Folder picker reset')
    };
};

export { FOLDER_PICKER_MODAL_ID, folderPickerModalDefinition, resolveFolderPickerModalElements, resolveFolderPickerModalScaffoldElements };
export type { FolderPickerModalElements, FolderPickerModalScaffoldElements };
