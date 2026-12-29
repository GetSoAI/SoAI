/* SoAI - Committed pane proportions and divider presentation [frontend/assets/ts/core/pagepanes/resizeLayout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue, syncStyleProperty } from '@core/dom/patching.ts';
import { i18n } from '@core/i18n/index.ts';
import { ChangeNotificationSource } from '@core/primitives/changeNotificationSource.ts';
import { PagePaneHeaderPresentation } from '@core/pagepanes/headerPresentation.ts';
import { PagePaneShellHeaderState } from '@core/pagepanes/shellHeaderState.ts';
import { PagePaneDividerGutters } from '@core/pagepanes/dividerGutters.ts';
import { allocatePaneWidths, PAGE_PANE_MINIMUM_WIDTH } from '@core/pagepanes/sizing.ts';
import type { PaneCapacityMeasurement } from '@core/pagepanes/capacity.ts';

const paneSizing = new WeakMap<HTMLElement, PagePaneSizing>();
const sameRoots = (left: readonly HTMLElement[], right: readonly HTMLElement[]): boolean => left.length === right.length && left.every((root, index) => root === right[index]);
const PANE_WEIGHT_PRECISION = 10_000;

class PagePaneSizing {
    readonly root: HTMLElement;
    readonly #headerPresentation: PagePaneHeaderPresentation;
    readonly #shellHeaderState: PagePaneShellHeaderState;
    readonly #dividerGutters: PagePaneDividerGutters;
    readonly #changes = new ChangeNotificationSource();
    #restoredWeights: ReadonlyMap<string, number> | null = null;
    readonly dividers: HTMLElement[] = [];
    roots: readonly HTMLElement[] = [];
    proportions: readonly number[] = [];
    widths: readonly number[] = [];
    allocation: PaneCapacityMeasurement | null = null;
    cancelGesture: (() => void) | null = null;
    #displayed: readonly HTMLElement[] = [];
    #blocked = true;

    constructor(root: HTMLElement) {
        if (paneSizing.has(root)) throw new Error('Pane sizing already owns this workspace');
        this.root = root;
        this.#headerPresentation = new PagePaneHeaderPresentation(root);
        this.#shellHeaderState = new PagePaneShellHeaderState(root);
        this.#dividerGutters = new PagePaneDividerGutters(root);
        paneSizing.set(root, this);
    }

    subscribe(listener: () => void): () => boolean {
        return this.#changes.subscribe(listener);
    }

    commitRoots(roots: readonly HTMLElement[]): void {
        if (sameRoots(this.roots, roots)) return;
        this.cancelGesture?.();
        this.roots = [...roots];
        this.commitProportions(roots.map((root) => this.#restoredWeights?.get(root.dataset['pagePaneId'] ?? '') ?? 1));
    }

    commitProportions(proportions: readonly number[]): void {
        this.proportions = [...proportions];
        this.#changes.notify();
    }

    stageRestoredWeights(weights: ReadonlyMap<string, number> | null): void {
        this.#restoredWeights = weights;
        if (weights !== null) this.commitProportions(this.roots.map((root) => weights.get(root.dataset['pagePaneId'] ?? '') ?? 1));
    }

    readWeights(): ReadonlyMap<string, number> {
        const total = this.proportions.reduce((sum, proportion) => sum + proportion, 0);
        return new Map(
            this.roots.flatMap((root, index) => {
                const paneId = root.dataset['pagePaneId'];
                const proportion = this.proportions[index];
                return paneId === undefined || proportion === undefined || total <= 0 ? [] : [[paneId, Math.max(1, Math.round((proportion / total) * PANE_WEIGHT_PRECISION)) / PANE_WEIGHT_PRECISION]];
            })
        );
    }

    restoreProportions(proportions: readonly number[]): void {
        this.proportions = proportions;
        this.project(this.#displayed, this.#blocked);
    }

    setAllocation(allocation: PaneCapacityMeasurement | null): void {
        const previous = this.allocation;
        if (previous?.contentWidth === allocation?.contentWidth && previous?.gap === allocation?.gap && previous?.paneBorderWidth === allocation?.paneBorderWidth && previous?.viewport.width === allocation?.viewport.width && previous?.viewport.height === allocation?.viewport.height && previous?.connected === allocation?.connected) return;
        this.cancelGesture?.();
        this.allocation = allocation;
        this.project(this.#displayed, this.#blocked);
    }

    project(roots: readonly HTMLElement[], blocked: boolean): void {
        this.#displayed = [...roots];
        this.#blocked = blocked;
        if (blocked) this.cancelGesture?.();
        const allocation = this.allocation;
        const count = roots.length;
        const proportions = sameRoots(this.roots, roots) ? this.proportions : roots.map(() => 1);
        const widths = allocation ? allocatePaneWidths(allocation.contentWidth - allocation.gap * (count - 1) - allocation.paneBorderWidth * count, proportions) : null;
        if (widths === null || count < 2 || this.root.hasAttribute('data-pane-reserve')) {
            syncStyleProperty(this.root, '--page-pane-columns', '');
            this.widths = [];
            this.#renderDividers(false);
            return;
        }
        this.widths = widths;
        this.applyWidths(widths);
        this.#renderDividers(!blocked && sameRoots(this.roots, roots));
    }

    applyWidths(widths: readonly number[]): void {
        const allocation = this.allocation;
        if (!allocation) return;
        this.widths = [...widths];
        syncStyleProperty(this.root, '--page-pane-columns', widths.map((width) => `${String(width + allocation.paneBorderWidth)}px`).join(' '));
        for (let index = 0; index < this.dividers.length; index += 1) {
            const divider = this.dividers[index];
            const first = widths[index];
            const second = widths[index + 1];
            if (!divider || first === undefined || second === undefined) continue;
            const total = first + second;
            syncAttributeValue(divider, 'aria-valuemin', String((PAGE_PANE_MINIMUM_WIDTH / total) * 100));
            syncAttributeValue(divider, 'aria-valuemax', String(((total - PAGE_PANE_MINIMUM_WIDTH) / total) * 100));
            syncAttributeValue(divider, 'aria-valuenow', String((first / total) * 100));
            syncAttributeValue(divider, 'aria-valuetext', i18n.t('pagePanes.resizeValue', { first: i18n.formatNumber(Math.round(first)), second: i18n.formatNumber(Math.round(second)) }));
        }
    }

    refreshLabels = (): void => {
        for (let index = 0; index < this.dividers.length; index += 1) {
            const divider = this.dividers[index];
            if (!divider) continue;
            const first = this.roots[index];
            const second = this.roots[index + 1];
            const title = (root: HTMLElement | undefined): string => (root ? (dom.resolve(':scope > .page-pane-chrome > span[id]', root)?.textContent ?? i18n.t('pagePanes.title')) : i18n.t('pagePanes.title'));
            syncAttributeValue(divider, 'aria-label', i18n.t('pagePanes.resizeDivider', { first: title(first), second: title(second) }));
        }
        this.applyWidths(this.widths);
    };

    reset(): void {
        this.cancelGesture?.();
        this.roots = [];
        this.proportions = [];
        this.#restoredWeights = null;
        this.allocation = null;
        this.project([], true);
    }

    dispose(): void {
        const failures: Error[] = [];
        runCleanupStepCollectingFailure(() => this.reset(), failures);
        this.#changes.clear();
        runCleanupStepCollectingFailure(() => this.#headerPresentation.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#shellHeaderState.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#dividerGutters.dispose(), failures);
        for (const divider of this.dividers.splice(0)) runCleanupStepCollectingFailure(() => divider.remove(), failures);
        runCleanupStepCollectingFailure(() => syncStyleProperty(this.root, '--page-pane-columns', ''), failures);
        paneSizing.delete(this.root);
        throwCollectedCleanupFailures(failures);
    }

    #renderDividers(available: boolean): void {
        const count = Math.max(0, this.roots.length - 1, this.#blocked && this.root.hasAttribute('data-presence-suspended') ? this.dividers.length : 0);
        while (this.dividers.length > count) {
            const divider = this.dividers.pop();
            if (divider?.contains(this.root.ownerDocument.activeElement)) {
                const focused = this.roots.find((root) => root.dataset['paneFocused'] === 'true');
                if (focused instanceof HTMLElement) focused.focus({ preventScroll: true });
            }
            divider?.remove();
        }
        while (this.dividers.length < count) {
            const divider = this.root.ownerDocument.createElement('div');
            divider.className = 'page-pane-divider split-divider';
            const cap = this.root.ownerDocument.createElement('span');
            cap.className = 'page-pane-divider__cap';
            cap.setAttribute('aria-hidden', 'true');
            const grip = this.root.ownerDocument.createElement('span');
            grip.className = 'page-pane-divider__grip split-divider__grip';
            grip.setAttribute('aria-hidden', 'true');
            divider.append(cap, grip);
            divider.setAttribute('role', 'separator');
            divider.setAttribute('aria-orientation', 'vertical');
            divider.dataset['paneDividerIndex'] = String(this.dividers.length);
            this.root.append(divider);
            this.dividers.push(divider);
        }
        for (let index = 0; index < this.dividers.length; index += 1) {
            const divider = this.dividers[index];
            const first = this.roots[index];
            const second = this.roots[index + 1];
            if (!divider) continue;
            syncAttributeValue(divider, 'aria-disabled', String(!available));
            divider.tabIndex = available ? 0 : -1;
            divider.hidden = !available && !divider.hasAttribute('data-pane-divider-moving');
            if (!first || !second) continue;
            if (!first.id) first.id = `page-pane-${first.dataset['pagePaneId']}`;
            if (!second.id) second.id = `page-pane-${second.dataset['pagePaneId']}`;
            syncAttributeValue(divider, 'aria-controls', `${first.id} ${second.id}`);
        }
        this.refreshLabels();
        this.#headerPresentation.update(this.roots);
        this.#dividerGutters.update(this.roots, this.dividers);
    }
}

export { PagePaneSizing, paneSizing };
