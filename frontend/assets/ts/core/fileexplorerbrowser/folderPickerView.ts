/* SoAI - Shared file explorer browser folder picker view [frontend/assets/ts/core/fileexplorerbrowser/folderPickerView.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderFileBrowserAddressBar } from '@core/fileexplorerbrowser/addressBarMarkup.ts';
import { resolveFileExplorerBrowserStatusMessage } from '@core/fileexplorerbrowser/errorMessages.ts';
import type { FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import { FOLDER_PICKER_ACTION_NAVIGATE_HOME, FOLDER_PICKER_ACTION_NAVIGATE_NEXT, FOLDER_PICKER_ACTION_NAVIGATE_PREVIOUS, FOLDER_PICKER_ACTION_NAVIGATE_UP, FOLDER_PICKER_ACTION_PATH_EDIT_SAVE, FOLDER_PICKER_ACTION_REFRESH, FOLDER_PICKER_ACTION_SORT, FOLDER_PICKER_ACTION_TOGGLE_VIEW_MODE } from '@core/fileexplorerbrowser/folderPickerModalContracts.ts';
import { createFileBrowserSortControlDefinition } from '@core/fileexplorerbrowser/sortControl.ts';
import { renderFileBrowserStatusBar, renderFileBrowserTable } from '@core/fileexplorerbrowser/tableMarkup.ts';
import type { FileBrowserViewModeValue } from '@core/fileexplorerbrowser/viewMode.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderModalFooterActionButton, renderModalFooterCloseButton } from '@core/modals/footerButtons.ts';
import { renderDynamicSplitModalFooterContent } from '@core/modals/scaffold.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderSearchField } from '@core/ui/searchField.ts';
import type { SortState } from '@core/ui/tables/sortableTable.ts';
import { renderSortControl, type SortControlDefinition } from '@core/uiprimitives/sortableList.ts';

interface FolderPickerViewOptions {
    readonly modalId: string;
    readonly message: string;
    readonly hostMode: boolean;
    readonly browseOnly: boolean;
    readonly resetLabel: string | null;
    readonly viewMode: FileBrowserViewModeValue;
    readonly sortState: SortState<FileExplorerSortColumn>;
}

const resolveBrowserErrorMessage = (error: Error): string =>
    resolveFileExplorerBrowserStatusMessage(error, {
        forbidden: (): string => i18n.t('common.folderPicker.forbidden'),
        missing: (): string => i18n.t('common.folderPicker.notFound'),
        precondition: (): string => i18n.t('common.folderPicker.loadFailed'),
        unprocessable: (message: string): string => message,
        fallback: (): string => i18n.t('common.folderPicker.loadFailed')
    });

const createFolderPickerSortControlDefinition = (modalId: string, state: SortState<FileExplorerSortColumn>, hidden: boolean): SortControlDefinition<FileExplorerSortColumn> =>
    createFileBrowserSortControlDefinition(state, {
        id: modalUiId(modalId, 'sort'),
        className: 'folder-picker-sort',
        shellClassName: 'file-explorer-sort-shell folder-picker-sort-shell',
        ariaLabel: i18n.t('common.folderPicker.sort'),
        hidden
    });

const renderFolderPickerNavigationExtras = (options: FolderPickerViewOptions): TrustedHtml => {
    const rootSelector = options.hostMode ? uiHtml`<select id="${uiAttr(modalUiId(options.modalId, 'root'))}" class="form-input folder-picker-root u-hidden" dir="ltr" aria-label="${uiAttr(i18n.t('common.folderPicker.filesystemRoot'))}"></select>` : EMPTY_UI_HTML;
    const sortControl = renderSortControl(createFolderPickerSortControlDefinition(options.modalId, options.sortState, options.viewMode !== 'icons'));
    return uiHtml`<button type="button" id="${uiAttr(modalUiId(options.modalId, 'view-mode'))}" class="ui-icon-button file-explorer-address-bar__navigate folder-picker-view-toggle" data-action="${uiAttr(FOLDER_PICKER_ACTION_TOGGLE_VIEW_MODE)}" ${renderLabelAttributes(options.viewMode === 'icons' ? i18n.t('fileExplorer.actions.listView') : i18n.t('fileExplorer.actions.iconView'))}></button>${sortControl}${rootSelector}`;
};

const renderFolderPickerAddressBar = (options: FolderPickerViewOptions): TrustedHtml => {
    const { modalId } = options;
    return renderFileBrowserAddressBar({
        idPrefix: modalId,
        actions: {
            navigatePrevious: FOLDER_PICKER_ACTION_NAVIGATE_PREVIOUS,
            navigateNext: FOLDER_PICKER_ACTION_NAVIGATE_NEXT,
            navigateUp: FOLDER_PICKER_ACTION_NAVIGATE_UP,
            navigateHome: FOLDER_PICKER_ACTION_NAVIGATE_HOME,
            refresh: FOLDER_PICKER_ACTION_REFRESH,
            pathEditSave: FOLDER_PICKER_ACTION_PATH_EDIT_SAVE
        },
        labels: {
            addressBar: i18n.t('common.folderPicker.addressBar'),
            breadcrumb: i18n.t('fileExplorer.aria.breadcrumb'),
            previous: i18n.t('fileExplorer.actions.previous'),
            next: i18n.t('fileExplorer.actions.next'),
            up: i18n.t('fileExplorer.actions.up'),
            home: i18n.t('common.folderPicker.home'),
            editPath: i18n.t('fileExplorer.actions.editPath'),
            refresh: i18n.t('common.folderPicker.refresh'),
            go: i18n.t('fileExplorer.actions.go')
        },
        searchContainerId: modalUiId(modalId, 'search-container'),
        searchContent: renderSearchField({ inputId: modalUiId(modalId, 'search'), placeholder: i18n.t('common.folderPicker.searchPlaceholder') }),
        navigationExtras: renderFolderPickerNavigationExtras(options),
        getIconSync
    });
};

const renderFolderPickerModalMarkup = (options: FolderPickerViewOptions): { body: TrustedHtml; footer: TrustedHtml } => {
    const { modalId } = options;
    const cancelButton = renderModalFooterCloseButton({ modalId, id: modalUiId(modalId, 'cancel'), text: i18n.t('common.cancel'), localize: false });
    const resetButton = options.resetLabel !== null && !options.browseOnly ? renderModalFooterActionButton({ id: modalUiId(modalId, 'reset'), text: options.resetLabel, localize: false }) : EMPTY_UI_HTML;
    const confirmButton = options.browseOnly ? undefined : renderModalFooterActionButton({ id: modalUiId(modalId, 'confirm'), text: i18n.t('common.folderPicker.select'), variant: 'accent', localize: false });
    const table = renderFileBrowserTable({ tableId: modalUiId(modalId, 'table'), rowsBodyId: modalUiId(modalId, 'rows'), sortAction: FOLDER_PICKER_ACTION_SORT, sortState: options.sortState, loadingLabel: i18n.t('common.folderPicker.loading') });
    const body = uiHtml`<div class="folder-picker-panel file-browser-panel"><p id="${uiAttr(modalUiId(modalId, 'message'))}" class="folder-picker-message"${options.message ? EMPTY_UI_HTML : uiHtml` hidden`}>${uiText(options.message)}</p>${renderFolderPickerAddressBar(options)}<p id="${uiAttr(modalUiId(modalId, 'feedback'))}" class="folder-picker-feedback" role="alert" hidden></p><section id="${uiAttr(modalUiId(modalId, 'browser'))}" class="file-explorer-layout folder-picker-browser" data-view-mode="${uiAttr(options.viewMode)}"><section class="file-explorer-card file-explorer-table-wrap">${table}${renderFileBrowserStatusBar({ idPrefix: modalId, selection: false })}</section></section></div>`;
    return { body, footer: renderDynamicSplitModalFooterContent({ left: uiHtml`${cancelButton}${resetButton}`, right: confirmButton }) };
};

export { createFolderPickerSortControlDefinition, renderFolderPickerModalMarkup, resolveBrowserErrorMessage };
export type { FolderPickerViewOptions };
