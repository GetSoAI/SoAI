/* SoAI - Shared UI primitives controller [frontend/assets/ts/core/uiprimitives/viewmode/controller.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { findDescendantById } from '@core/dom/domResolver.ts';
import { setSelectValueAndSyncDefault } from '@core/dom/selectSelection.ts';
import { applyViewModeButton } from '@core/uiprimitives/viewmode/button.ts';
import { i18n } from '@core/i18n/index.ts';
import { createViewModeValidator, persistViewMode } from '@core/uiprimitives/viewmode/storage.ts';
import type { ViewMode, ViewModeControllerOptions, ViewModeOption } from '@core/uiprimitives/viewmode/types.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';

class ViewModeController {
    readonly #root: HTMLElement;
    readonly #button: HTMLButtonElement;
    readonly #modes: readonly [ViewMode, ViewMode];
    readonly #storageKey: string;
    readonly #labels: Record<ViewMode, string>;
    readonly #icons: Record<ViewMode, IconName>;
    readonly #getIconSync: ViewModeControllerOptions['getIconSync'];
    readonly #onModeChanging: ((mode: ViewMode) => void) | null;
    readonly #onModeChanged: ((mode: ViewMode) => void) | null;
    readonly #menuChoice: HTMLSelectElement | null;
    #mode: ViewMode;

    constructor(options: ViewModeControllerOptions) {
        const validate = createViewModeValidator(options.modes);
        if (!validate(options.activeMode)) {
            throw new Error(`Invalid initial view mode "${options.activeMode}"`);
        }
        const rootMode = options.root.dataset['viewMode'];
        if (rootMode !== options.activeMode) {
            options.root.dataset['viewMode'] = options.activeMode;
        }
        this.#root = options.root;
        this.#button = options.button;
        this.#modes = options.modes;
        this.#storageKey = options.storageKey;
        this.#labels = options.labels;
        this.#icons = options.icons;
        this.#getIconSync = options.getIconSync;
        this.#onModeChanging = options.onModeChanging ?? null;
        this.#onModeChanged = options.onModeChanged ?? null;
        this.#mode = options.activeMode;
        this.#menuChoice = this.#createMenuChoice();
        this.#apply();
    }

    getMode(): ViewMode {
        return this.#mode;
    }

    setMode(mode: ViewMode): void {
        const validate = createViewModeValidator(this.#modes);
        if (!validate(mode)) {
            throw new Error(`Unsupported view mode "${mode}"`);
        }
        if (mode === this.#mode) {
            this.#apply();
            return;
        }
        this.#onModeChanging?.(mode);
        this.#mode = mode;
        this.#root.dataset['viewMode'] = mode;
        persistViewMode(this.#storageKey, mode);
        this.#apply();
        this.#onModeChanged?.(mode);
    }

    toggle(): void {
        this.setMode(this.#mode === this.#modes[0] ? this.#modes[1] : this.#modes[0]);
    }

    #createMenuChoice(): HTMLSelectElement | null {
        const button = this.#button;
        const menu = button.parentElement;
        if (!button.id || !menu?.matches('.page-actions__menu')) return null;
        const documentRef = button.ownerDocument;
        const shell = documentRef.createElement('span');
        shell.className = 'dropdown-select command-menu-view-mode';
        shell.setAttribute('data-command-menu-group', 'view');
        const order = button.getAttribute('data-page-actions-menu-order');
        if (order !== null) shell.setAttribute('data-page-actions-menu-order', order);
        const select = documentRef.createElement('select');
        select.id = `${button.id}-choice`;
        select.className = 'page-header-filter-select';
        select.dataset['commandMenuInlineControl'] = button.id;
        for (const mode of this.#modes) {
            const option = documentRef.createElement('option');
            option.value = mode;
            option.textContent = this.#labels[mode];
            option.dataset['commandMenuIcon'] = this.#icons[mode];
            select.append(option);
        }
        select.addEventListener('change', () => {
            const validate = createViewModeValidator(this.#modes);
            if (validate(select.value)) this.setMode(select.value);
        });
        shell.append(select);
        button.dataset['commandMenuViewToggle'] = '';
        const existing = findDescendantById(menu, select.id)?.parentElement;
        if (existing?.matches('.command-menu-view-mode') && existing.parentElement === menu) existing.replaceWith(shell);
        else button.after(shell);
        return select;
    }

    #apply(): void {
        const option: ViewModeOption = {
            mode: this.#mode,
            icon: this.#icons[this.#mode],
            label: this.#labels[this.#mode],
            pressed: this.#mode === this.#modes[1]
        };
        applyViewModeButton(this.#button, option, (viewModeOption) => this.#getIconSync(viewModeOption.icon, { size: 24, strokeWidth: 1.5 }));
        if (this.#menuChoice) {
            this.#menuChoice.setAttribute('aria-label', i18n.t('common.view'));
            if (this.#menuChoice.value !== this.#mode) setSelectValueAndSyncDefault(this.#menuChoice, this.#mode);
        }
    }
}

export { ViewModeController };
