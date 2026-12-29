/* SoAI - File explorer page rendering layer header widget [frontend/assets/ts/pages/fileexplorer/rendering/FileExplorerHeaderWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderFileBrowserAddressBar } from '@core/fileexplorerbrowser/addressBarMarkup.ts';
import { resolveFileBrowserInitialViewMode, type FileBrowserViewModeValue } from '@core/fileexplorerbrowser/viewMode.ts';
import type { GenerateStandardHeaderOptions, HeaderActionDefinition } from '@core/routing/pages/pagetypes/public.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiHtml } from '@core/security/uiHtml.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import { renderSortControl } from '@core/uiprimitives/sortableList.ts';
import { FILE_EXPLORER_ACTION_NAVIGATE_HOME, FILE_EXPLORER_ACTION_NAVIGATE_NEXT, FILE_EXPLORER_ACTION_NAVIGATE_PREVIOUS, FILE_EXPLORER_ACTION_NAVIGATE_UP, FILE_EXPLORER_ACTION_NEW_ENTRY, FILE_EXPLORER_ACTION_OPEN_FOLDER_SETTINGS, FILE_EXPLORER_ACTION_PATH_EDIT_SAVE, FILE_EXPLORER_ACTION_REFRESH, FILE_EXPLORER_ACTION_TOGGLE_VIEW_MODE } from '@features/fileexplorer/public.ts';
import { FILE_EXPLORER_NEW_ENTRY_OPTION_VALUES, FILE_EXPLORER_SEARCH_CONTAINER_ID, FILE_EXPLORER_VIEW_MODE_STORAGE_KEY, type FileExplorerNewEntryOptionValue } from '@pages/fileexplorer/contracts/contracts.ts';
import { createFileExplorerSortControlDefinition, type FileExplorerSortState } from '@pages/fileexplorer/controllers/page/fileExplorerPageControlsController.ts';
import { buildFileExplorerCommandActions } from '@pages/fileexplorer/rendering/FileExplorerCommandActionsWidget.ts';

interface FileExplorerHeaderWidgetDependencies {
    viewportWidth: number;
    getIconSync: (iconName: IconName, options?: IconOptions) => TrustedHtml;
    generateStandardHeader: (options: GenerateStandardHeaderOptions) => TrustedHtml;
    sortState: FileExplorerSortState;
}

interface FileExplorerHeaderWidgetResult {
    header: TrustedHtml;
    initialViewMode: FileBrowserViewModeValue;
}

const resolveNewEntryLabel = (value: FileExplorerNewEntryOptionValue): string => {
    switch (value) {
        case '':
            return i18n.t('fileExplorer.actions.newEntryLabel');
        case 'folder':
            return i18n.t('fileExplorer.actions.createFolder');
        case 'file':
            return i18n.t('fileExplorer.actions.createFile');
        case 'uploadFiles':
            return i18n.t('fileExplorer.actions.pickUpload');
        case 'uploadFolder':
            return i18n.t('fileExplorer.actions.pickUploadFolder');
    }
};

const buildSortAction = (initialViewMode: FileBrowserViewModeValue, sortState: FileExplorerSortState): HeaderActionDefinition => {
    const definition = createFileExplorerSortControlDefinition(sortState, initialViewMode !== 'icons');
    return { type: 'custom', html: renderSortControl({ ...definition, attributes: { ...definition.attributes, 'data-page-actions-menu-order': 20, 'data-command-menu-group': 'view' } }) };
};

const buildViewModeAction = (dependencies: FileExplorerHeaderWidgetDependencies, initialViewMode: FileBrowserViewModeValue): HeaderActionDefinition => {
    const viewModeIconName: IconName = initialViewMode === 'icons' ? 'dashboard' : 'view-list';
    const viewModeLabel = initialViewMode === 'icons' ? i18n.t('fileExplorer.actions.iconView') : i18n.t('fileExplorer.actions.listView');
    return {
        type: 'button',
        content: uiHtml`${dependencies.getIconSync(viewModeIconName, { size: 24, strokeWidth: 1.5 })}<span>${viewModeLabel}</span>`,
        variant: 'ui-variant-neutral',
        class: 'file-explorer-view-mode-toggle',
        attributes: { 'data-page-actions-menu-order': 30, 'data-command-menu-group': 'view', 'data-action': FILE_EXPLORER_ACTION_TOGGLE_VIEW_MODE, id: 'file-explorer-view-mode-toggle', 'aria-pressed': initialViewMode === 'icons' ? 'true' : 'false' },
        ariaLabel: viewModeLabel
    };
};

const buildFolderSettingsAction = (dependencies: FileExplorerHeaderWidgetDependencies): HeaderActionDefinition => {
    const folderSettingsLabel = i18n.t('fileExplorer.actions.changeFolder');
    return {
        type: 'button',
        content: uiHtml`${dependencies.getIconSync('folder', { size: 24, strokeWidth: 1.5 })}<span>${folderSettingsLabel}</span>`,
        variant: 'ui-variant-neutral',
        class: 'file-explorer-folder-settings',
        attributes: { 'data-page-actions-menu-order': 160, 'data-action': FILE_EXPLORER_ACTION_OPEN_FOLDER_SETTINGS, id: 'file-explorer-folder-settings' },
        ariaLabel: folderSettingsLabel
    };
};

const buildNewEntryAction = (dependencies: FileExplorerHeaderWidgetDependencies): HeaderActionDefinition => ({
    type: 'filter',
    class: 'ui-variant-accent file-explorer-new-entry-shell',
    filter: {
        type: 'select',
        id: 'file-explorer-new-entry',
        icon: dependencies.getIconSync('add', { size: 24, strokeWidth: 1.5 }),
        attributes: {
            'data-page-actions-menu-order': 10,
            'data-action': FILE_EXPLORER_ACTION_NEW_ENTRY,
            'data-command-menu-icon': 'add',
            'data-page-actions-menu-close-on-change': 'true',
            'aria-label': i18n.t('fileExplorer.actions.newEntryLabel')
        },
        options: FILE_EXPLORER_NEW_ENTRY_OPTION_VALUES.map((value) => {
            const isPlaceholder = value === '';
            return { value, label: resolveNewEntryLabel(value), selected: isPlaceholder, hidden: isPlaceholder, disabled: isPlaceholder };
        })
    }
});

const renderFileExplorerHeaderWidget = (dependencies: FileExplorerHeaderWidgetDependencies): FileExplorerHeaderWidgetResult => {
    const initialViewMode = resolveFileBrowserInitialViewMode(FILE_EXPLORER_VIEW_MODE_STORAGE_KEY, dependencies.viewportWidth);
    const header = dependencies.generateStandardHeader({
        title: i18n.t('pages.fileExplorer.title'),
        description: i18n.t('pages.fileExplorer.description'),
        floating: true,
        contentAreaClass: 'file-explorer-content',
        actions: [buildSortAction(initialViewMode, dependencies.sortState), ...buildFileExplorerCommandActions(dependencies), buildFolderSettingsAction(dependencies), buildViewModeAction(dependencies, initialViewMode), buildNewEntryAction(dependencies)],
        toolbars: {
            id: 'file-explorer-chrome',
            ariaLabel: i18n.t('fileExplorer.aria.chrome'),
            html: renderFileBrowserAddressBar({
                idPrefix: 'file-explorer',
                actions: {
                    navigatePrevious: FILE_EXPLORER_ACTION_NAVIGATE_PREVIOUS,
                    navigateNext: FILE_EXPLORER_ACTION_NAVIGATE_NEXT,
                    navigateUp: FILE_EXPLORER_ACTION_NAVIGATE_UP,
                    navigateHome: FILE_EXPLORER_ACTION_NAVIGATE_HOME,
                    refresh: FILE_EXPLORER_ACTION_REFRESH,
                    pathEditSave: FILE_EXPLORER_ACTION_PATH_EDIT_SAVE
                },
                labels: {
                    addressBar: i18n.t('fileExplorer.aria.addressBar'),
                    breadcrumb: i18n.t('fileExplorer.aria.breadcrumb'),
                    previous: i18n.t('fileExplorer.actions.previous'),
                    next: i18n.t('fileExplorer.actions.next'),
                    up: i18n.t('fileExplorer.actions.up'),
                    home: i18n.t('fileExplorer.actions.home'),
                    editPath: i18n.t('fileExplorer.actions.editPath'),
                    refresh: i18n.t('fileExplorer.aria.refresh'),
                    go: i18n.t('fileExplorer.actions.go')
                },
                searchContainerId: FILE_EXPLORER_SEARCH_CONTAINER_ID,
                searchContent: EMPTY_UI_HTML,
                getIconSync: dependencies.getIconSync
            })
        }
    });
    return { header, initialViewMode };
};

export { renderFileExplorerHeaderWidget };
export type { FileExplorerHeaderWidgetDependencies };
