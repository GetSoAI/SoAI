/* SoAI - Automation page selection manager [frontend/assets/ts/pages/automation/controllers/windowrunstoolbar/selectionManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CSS_CLASSES } from '@core/cssConstants.ts';
import { resolve } from '@core/dom/dom.ts';
import { i18n } from '@core/i18n/index.ts';
import { SelectionState } from '@core/selection/state.ts';
import { shouldToggleSelectionForClick } from '@core/selection/clickGesture.ts';
import { syncSelectionActionVisibility, syncSelectionToolbarVisibility } from '@core/selection/toolbarVisibility.ts';
import { queryAutomationWindowRunItems } from '@pages/automation/controllers/windowrunstoolbar/dom.ts';
import type { AutomationWindowRunsToolbarUiRefs } from '@pages/automation/controllers/windowrunstoolbar/types.ts';

type SelectionManagerDependencies = {
    queueRender: () => void;
};

type SelectionModeOptions = {
    queueRender?: boolean | undefined;
};

class AutomationWindowRunsSelectionManager {
    readonly #dependencies: SelectionManagerDependencies;
    #ui: AutomationWindowRunsToolbarUiRefs | null = null;
    #totalRunsCount = 0;
    #mutationPending = false;
    readonly #selection = new SelectionState();

    constructor(dependencies: SelectionManagerDependencies) {
        this.#dependencies = dependencies;
    }

    bindUi(refs: AutomationWindowRunsToolbarUiRefs): void {
        this.#ui = refs;
        this.#syncToolbarUi();
        this.#syncRunItemSelection();
    }

    unbindUi(): void {
        this.#ui = null;
    }

    isActive(): boolean {
        return this.#selection.isActive();
    }

    has(zoneKey: string): boolean {
        return this.#selection.has(zoneKey);
    }

    keys(): ReadonlySet<string> {
        return this.#selection.keys();
    }

    list(): readonly string[] {
        return this.#selection.list();
    }

    size(): number {
        return this.#selection.size();
    }

    setMutationPending(pending: boolean): void {
        this.#mutationPending = pending;
        this.#syncToolbarUi();
    }

    setTotalRunsCount(count: number): void {
        this.#totalRunsCount = Number.isInteger(count) && count > 0 ? count : 0;
        if (this.#totalRunsCount < 2 && this.#selection.isActive()) {
            this.#selection.clear();
            this.#selection.setActive(false);
        }
        this.#syncToolbarUi();
        this.#syncRunItemSelection();
    }

    activate(options: SelectionModeOptions = {}): void {
        if (this.#totalRunsCount < 2) {
            return;
        }
        if (this.#selection.isActive()) {
            return;
        }
        this.#selection.clear();
        this.#selection.setActive(true);
        this.#syncToolbarUi();
        this.#syncRunItemSelection();
        if (options.queueRender !== false) {
            this.#dependencies.queueRender();
        }
    }

    deactivate(options: SelectionModeOptions = {}): void {
        if (!this.#selection.isActive()) {
            return;
        }
        this.#selection.clear();
        this.#selection.setActive(false);
        this.#syncToolbarUi();
        this.#syncRunItemSelection();
        if (options.queueRender !== false) {
            this.#dependencies.queueRender();
        }
    }

    reconcile(availableKeys: ReadonlySet<string>): void {
        const staleKeys = this.#selection.list().filter((key) => !availableKeys.has(key));
        if (staleKeys.length === 0) {
            return;
        }
        this.#selection.removeMany(staleKeys);
        this.#syncToolbarUi();
    }

    toggleOccurrence(zoneKey: string, event: Event | null): void {
        if (!this.#selection.isActive()) {
            return;
        }
        const key = zoneKey.trim();
        if (!key) {
            throw new Error('Automation window run selection requires a zone key');
        }
        if (!shouldToggleSelectionForClick(event, this.#selection.has(key))) return;
        this.#selection.toggle(key);
        this.#syncToolbarUi();
        this.#syncRunItemSelection(key);
    }

    #syncToolbarUi(): void {
        const ui = this.#ui;
        if (!ui) {
            return;
        }
        ui.totalRunsLabel.textContent = i18n.t('automation.pane.windowRuns.toolbar.totalRuns', { count: this.#totalRunsCount });
        const active = this.#selection.isActive();
        syncSelectionToolbarVisibility(
            {
                modeTarget: ui.runsList,
                toggleButton: ui.selectButton,
                batchActionsContainer: ui.batchActionsContainer,
                totalElements: [ui.totalRunsIcon, ui.totalRunsLabel],
                selectedElements: [ui.selectedCountIcon, ui.selectedCountLabel]
            },
            active
        );
        ui.selectButton.classList.toggle(CSS_CLASSES.HIDDEN, active || this.#totalRunsCount < 2);

        const count = this.#selection.size();
        ui.selectedCountLabel.textContent = i18n.t('automation.pane.windowRuns.toolbar.selectedCount', { count });
        const hasSelection = count > 0;
        ui.batchDeleteButton.disabled = !hasSelection || this.#mutationPending;
        syncSelectionActionVisibility(ui.batchDeleteButton, hasSelection);
        if (!active) {
            ui.batchDeleteButton.disabled = true;
            syncSelectionActionVisibility(ui.batchDeleteButton, false);
        }
    }

    #syncRunItemSelection(onlyKey: string | null = null): void {
        const ui = this.#ui;
        if (!ui) {
            return;
        }
        const active = this.#selection.isActive();
        for (const element of queryAutomationWindowRunItems(ui.runsList)) {
            const zoneKey = (element.dataset['zoneKey'] ?? '').trim();
            if (!zoneKey || (onlyKey !== null && zoneKey !== onlyKey)) {
                continue;
            }
            const selected = active && this.#selection.has(zoneKey);
            element.classList.toggle('is-batch-selected', selected);
            const hit = resolve('.automation-window-run-item-hit', element);
            if (active) {
                hit?.setAttribute('aria-pressed', selected ? 'true' : 'false');
            } else {
                hit?.removeAttribute('aria-pressed');
            }
        }
    }
}

export { AutomationWindowRunsSelectionManager };
export type { SelectionManagerDependencies };
