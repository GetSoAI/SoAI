/* SoAI - Shared file browser view mode ownership [frontend/assets/ts/core/fileexplorerbrowser/viewMode.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileBrowserGetIconSync } from '@core/fileexplorerbrowser/chromeContracts.ts';
import { resolveInitialViewMode, ViewModeController, type ViewMode } from '@core/uiprimitives/viewmode/public.ts';

type FileBrowserViewModeValue = Extract<ViewMode, 'list' | 'icons'>;

interface FileBrowserViewModeLabels {
    list: string;
    icons: string;
}

interface FileBrowserViewModeOptions {
    root: HTMLElement;
    button: HTMLButtonElement;
    sortSelect: HTMLSelectElement;
    sortShell: HTMLElement;
    storageKey: string;
    getIconSync: FileBrowserGetIconSync;
    labels: FileBrowserViewModeLabels;
    prepareCollectionViewModeChange: () => void;
    reapplyCollection: () => void;
    onActionsChanged: () => void;
}

const FILE_BROWSER_NARROW_ICON_VIEW_MAX_WIDTH = 640;

const toFileBrowserViewMode = (mode: string): FileBrowserViewModeValue => {
    if (mode === 'list' || mode === 'icons') {
        return mode;
    }
    throw new Error('Resolved file browser view mode is invalid');
};

const resolveFileBrowserInitialViewMode = (storageKey: string, viewportWidth: number): FileBrowserViewModeValue =>
    toFileBrowserViewMode(
        resolveInitialViewMode({
            storageKey,
            allowedModes: ['list', 'icons'],
            fallback: viewportWidth <= FILE_BROWSER_NARROW_ICON_VIEW_MAX_WIDTH ? 'icons' : 'list'
        })
    );

class FileBrowserViewMode {
    readonly #sortSelect: HTMLSelectElement;
    readonly #controller: ViewModeController;

    constructor(options: FileBrowserViewModeOptions) {
        const initial = options.root.dataset['viewMode'];
        if (initial !== 'list' && initial !== 'icons') {
            throw new Error('File browser root element is missing a valid data-view-mode attribute');
        }
        this.#sortSelect = options.sortSelect;
        this.#controller = new ViewModeController({
            root: options.root,
            button: options.button,
            modes: ['list', 'icons'],
            activeMode: initial,
            storageKey: options.storageKey,
            labels: {
                cards: options.labels.icons,
                list: options.labels.list,
                icons: options.labels.icons
            },
            icons: {
                cards: 'dashboard',
                list: 'view-list',
                icons: 'dashboard'
            },
            getIconSync: options.getIconSync,
            onModeChanging: () => options.prepareCollectionViewModeChange(),
            onModeChanged: (mode) => {
                this.#sortSelect.hidden = mode !== 'icons';
                options.sortShell.classList.toggle('u-hidden', mode !== 'icons' || options.root.classList.contains('is-selection-mode'));
                options.onActionsChanged();
                options.reapplyCollection();
            }
        });
        this.#sortSelect.hidden = initial !== 'icons';
        options.sortShell.classList.toggle('u-hidden', initial !== 'icons' || options.root.classList.contains('is-selection-mode'));
    }

    getMode(): FileBrowserViewModeValue {
        return toFileBrowserViewMode(this.#controller.getMode());
    }

    toggle(): void {
        this.#controller.toggle();
    }
}

export { FileBrowserViewMode, resolveFileBrowserInitialViewMode };
export type { FileBrowserViewModeLabels, FileBrowserViewModeOptions, FileBrowserViewModeValue };
