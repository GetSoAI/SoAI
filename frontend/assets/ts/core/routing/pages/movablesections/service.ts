/* SoAI - Shared routing movable sections service [frontend/assets/ts/core/routing/pages/movablesections/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isPresenceExiting, setPresenceHidden } from '@core/animations/presence/public.ts';
import { isPresentationOwnerMutationAllowed } from '@core/presentationOwner.ts';
import type { GridPosition } from '@core/routing/pages/pagetypes/public.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { MovableDragState, MovableGridMetrics, MovableLongPressHandler, MovableSectionBlueprint, MovableSectionId, MovableSectionLayoutConfig, MovableSectionLayoutDependencies, MovableSectionLayoutHost, MovableSectionLayoutStorage } from '@core/routing/pages/movablesections/types.ts';
import { cancelMovableSectionDrag, registerMovableSectionDrag } from '@core/routing/pages/movablesections/drag.ts';
import { finishMovableDropIndicators } from '@core/routing/pages/movablesections/dropIndicator.ts';
import { MovableEditWiggle } from '@core/routing/pages/movablesections/editMotion.ts';
import { applyMovableGridLayout, applyMovableGridMetrics, movableGridMetricsEqual, resolveMovableSectionElement, resolveMovableSectionElements, toggleMovableGridMode } from '@core/routing/pages/movablesections/grid.ts';
import { readMovableHiddenSectionIds, readMovableLayoutDocument, writeMovableHiddenSectionIds, writeMovableLayoutDocument } from '@core/routing/pages/movablesections/layoutDocument.ts';
import { movableLayoutsEqual, normalizeLayout, resolveDisplayLayout, resolveDraggedLayout } from '@core/routing/pages/movablesections/normalization.ts';
import { createInitialMovableGridPresentation, isMovableCollapsedColumns, resolveMovableGridMetricsForColumns, resolveMovableGridPresentation, validateMovableGridSettings } from '@core/routing/pages/movablesections/responsive.ts';
import { createMovableSectionElement, renderMovableSections } from '@core/routing/pages/movablesections/rendering.ts';
import { disposeMovableSectionBindings, initializeMovableSectionRuntimeBindings, resetMovableSectionRuntimeBindings, type MovableSectionRuntimeBindingTarget } from '@core/routing/pages/movablesections/runtimeBindings.ts';
import { presentMovableSectionVisibility, resolveMovableHideButton, settleMovableLayout } from '@core/routing/pages/movablesections/sectionVisibility.ts';
import type { AutoScroller } from '@core/ui/AutoScroller.ts';
import type { GridAnimator } from '@core/ui/GridAnimator.ts';

const LAYOUT_EDITING_ATTRIBUTE = 'data-layout-editing';

class MovableSectionLayout<TSectionId extends MovableSectionId> implements MovableSectionRuntimeBindingTarget<TSectionId> {
    readonly owner: PresentationOwner;
    host: MovableSectionLayoutHost;
    storage: MovableSectionLayoutStorage;
    config: MovableSectionLayoutConfig<TSectionId>;
    positions: Map<TSectionId, GridPosition> = new Map();
    columnLayouts: Map<number, Map<TSectionId, GridPosition>> = new Map();
    hidden: Set<TSectionId> = new Set();
    gridElement: HTMLElement | null = null;
    metrics: MovableGridMetrics | null = null;
    dragState: MovableDragState<TSectionId> | null = null;
    sectionDisposers: Array<() => void> = [];
    collapsed = false;
    locked = true;
    suppressNextClick = false;
    longPressHandler: MovableLongPressHandler | null = null;
    longPressCancel: (() => void) | null = null;
    readonly editMotion = new MovableEditWiggle();
    responsiveDisposers: Array<() => void> = [];
    gridAnimator: GridAnimator | null = null;
    autoScroller: AutoScroller | null = null;
    blueprints: Map<TSectionId, MovableSectionBlueprint> = new Map();
    currentColumns: number;
    #hasMeasuredLayout = false;
    #persistable = true;
    #storedHiddenIds: readonly string[] = [];
    #sectionShownListener: ((id: TSectionId, section: HTMLElement) => void) | null = null;

    constructor({ owner, host, storage, config }: MovableSectionLayoutDependencies<TSectionId>) {
        validateMovableGridSettings(config.settings);
        this.owner = owner;
        this.host = host;
        this.storage = storage;
        this.config = config;
        this.currentColumns = config.settings.columns;
    }

    setEditing(editing: boolean): void {
        this.locked = !editing;
        if (!editing) cancelMovableSectionDrag(this);
        const grid = this.gridElement;
        if (grid) {
            const sections = resolveMovableSectionElements(grid, this.config.sectionSelector);
            if (editing) this.editMotion.start(grid, sections);
            else this.editMotion.stop();
            grid.toggleAttribute(LAYOUT_EDITING_ATTRIBUTE, editing);
            for (const section of sections) section.classList.toggle('is-locked', !editing);
        }
        this.longPressCancel?.();
        this.syncHideButtons();
    }

    setLongPressHandler(handler: MovableLongPressHandler | null): void {
        this.longPressHandler = handler;
        if (!handler) this.longPressCancel?.();
    }

    setSectionShownListener(listener: ((id: TSectionId, section: HTMLElement) => void) | null): void {
        this.#sectionShownListener = listener;
    }

    load(blueprints: ReadonlyMap<TSectionId, MovableSectionBlueprint>): void {
        this.blueprints = new Map(blueprints);
        this.#readStorage();
    }

    initialize(): void {
        initializeMovableSectionRuntimeBindings(this);
    }

    renderSections(): { fragment: DocumentFragment; rendered: Array<{ id: TSectionId; section: HTMLElement }> } {
        this.longPressCancel?.();
        cancelMovableSectionDrag(this);
        disposeMovableSectionBindings(this);
        return renderMovableSections(this.blueprints, this.positions, this.config, {
            createSection: (sectionId: TSectionId, blueprint: MovableSectionBlueprint, position: GridPosition): HTMLElement =>
                createMovableSectionElement(sectionId, blueprint, position, {
                    config: this.config,
                    createSection: (id: string, options) => this.host.createSection(id, options),
                    registerDrag: (section: HTMLElement, id: TSectionId): void => registerMovableSectionDrag(this, section, id),
                    state: { locked: this.locked, collapsed: this.collapsed, hidden: this.hidden.has(sectionId) }
                })
        });
    }

    applyInitialLayout(): void {
        this.applyLayout(this.getDisplayLayout());
    }

    updateResponsiveLayout(): void {
        if (!this.gridElement) {
            return;
        }
        const presentation = resolveMovableGridPresentation(this.gridElement, this.config.settings);
        if (!presentation) {
            return;
        }
        const firstMeasurement = !this.#hasMeasuredLayout;
        this.#hasMeasuredLayout = true;
        const columnsChanged = presentation.metrics.columns !== this.currentColumns;
        const collapsedChanged = presentation.collapsed !== this.collapsed;
        const metricsChanged = !movableGridMetricsEqual(this.metrics, presentation.metrics);
        if (!firstMeasurement && !columnsChanged && !collapsedChanged && !metricsChanged) {
            return;
        }
        if (this.dragState) {
            cancelMovableSectionDrag(this);
        }
        this.currentColumns = presentation.metrics.columns;
        this.collapsed = presentation.collapsed;
        if (collapsedChanged) {
            this.toggleGridMode(this.collapsed);
        }
        if (columnsChanged || collapsedChanged) {
            this.gridAnimator?.clearAllAnimations();
            finishMovableDropIndicators(this.gridElement);
            this.applyLayout(this.getDisplayLayout(), presentation.metrics);
            return;
        }
        this.commitMetrics(presentation.metrics);
    }

    applyLayout(layout: Map<TSectionId, GridPosition>, metrics: MovableGridMetrics | null = null): void {
        const gridElement = this.gridElement;
        if (!gridElement) return;
        applyMovableGridLayout(gridElement, layout, {
            sectionIdAttribute: this.config.sectionIdAttribute,
            collapsedClassName: 'is-collapsed',
            updateStyle: (element, property, value) => this.host.updateStyle(element, property, value),
            applyGridPosition: (element, position) => this.host.applyGridPosition(element, position)
        });
        if (metrics) {
            this.commitMetrics(metrics);
            return;
        }
        this.refreshMetrics();
    }

    toggleGridMode(collapsed: boolean): void {
        const gridElement = this.gridElement;
        if (!gridElement) return;
        toggleMovableGridMode(gridElement, collapsed, {
            sectionSelector: this.config.sectionSelector,
            collapsedClassName: 'is-collapsed',
            updateStyle: (element, property, value) => this.host.updateStyle(element, property, value)
        });
    }

    getDisplayLayout(): Map<TSectionId, GridPosition> {
        return this.#resolveDisplayLayout(this.currentColumns, this.collapsed);
    }

    refreshMetrics(): void {
        const grid = this.gridElement;
        if (!grid) return;
        const metrics = resolveMovableGridMetricsForColumns(grid, this.config.settings, this.currentColumns);
        if (metrics) {
            this.commitMetrics(metrics);
        }
    }

    getSectionIds(): TSectionId[] {
        return Array.from(this.blueprints.keys());
    }

    isSectionVisible(id: TSectionId): boolean {
        return this.blueprints.has(id) && !this.hidden.has(id);
    }

    canHideSection(id: TSectionId): boolean {
        return this.isSectionVisible(id) && !this.config.fixedSectionIds.has(id) && this.#visibleIds().length > 1;
    }

    commitDisplayLayout(layout: Map<TSectionId, GridPosition>): void {
        const changed = !movableLayoutsEqual(layout, this.getDisplayLayout());
        if (changed && this.currentColumns === this.config.settings.columns && !this.collapsed) {
            for (const [id, position] of layout.entries()) this.positions.set(id, position);
        } else if (changed) {
            this.columnLayouts.set(this.currentColumns, new Map([...(this.columnLayouts.get(this.currentColumns) ?? []), ...layout]));
        }
        this.applyLayout(this.getDisplayLayout());
        if (changed) this.#persist({ layout: true, hidden: false });
    }

    hideSection(id: TSectionId): boolean {
        const section = this.#resolveSection(id);
        if (!section || this.dragState || !this.canHideSection(id)) return false;
        this.hidden.add(id);
        this.#persist({ layout: false, hidden: true });
        presentMovableSectionVisibility(this, section, false);
        this.syncHideButtons();
        return true;
    }

    showSection(id: TSectionId): boolean {
        const section = this.#resolveSection(id);
        const remembered = this.positions.get(id);
        if (!section || !remembered || this.dragState || !this.hidden.has(id)) return false;
        const settings = this.config.settings;
        const scopes: Array<[number, boolean, Map<TSectionId, GridPosition>]> = [[settings.columns, false, this.positions], ...Array.from(this.columnLayouts, ([columns, target]): [number, boolean, Map<TSectionId, GridPosition>] => [columns, isMovableCollapsedColumns(settings, columns), target])];
        for (const [columns, collapsed, target] of scopes) {
            const display = this.#resolveDisplayLayout(columns, collapsed);
            for (const [placedId, placed] of resolveDraggedLayout(display, id, target.get(id) ?? remembered, columns).entries()) target.set(placedId, placed);
        }
        this.hidden.delete(id);
        this.#persist({ layout: true, hidden: true });
        this.#revealSection(id, section);
        this.syncHideButtons();
        return true;
    }

    reloadFromStorage(): void {
        if (this.dragState || !this.gridElement) return;
        const previousHidden = new Set(this.hidden);
        const previousLayout = this.getDisplayLayout();
        this.#readStorage();
        const toggled = this.getSectionIds().filter((id): boolean => previousHidden.has(id) !== this.hidden.has(id));
        for (const id of toggled) {
            const section = this.#resolveSection(id);
            if (!section) continue;
            if (this.hidden.has(id)) presentMovableSectionVisibility(this, section, false);
            else this.#revealSection(id, section);
        }
        if (toggled.length === 0 && !movableLayoutsEqual(previousLayout, this.getDisplayLayout())) {
            settleMovableLayout(this, (): void => this.applyLayout(this.getDisplayLayout()));
        }
        this.syncHideButtons();
    }

    syncHideButtons(): void {
        for (const id of this.getSectionIds()) {
            const section = this.#resolveSection(id);
            const button = section ? resolveMovableHideButton(section) : null;
            if (!button) continue;
            if (this.locked || !this.canHideSection(id)) setPresenceHidden(button, true);
            else if (isPresenceExiting(button)) setPresenceHidden(button, false);
            else button.hidden = false;
        }
    }

    getActiveColumns(): number {
        return this.currentColumns;
    }

    initializeResponsiveLayout(): void {
        const grid = this.gridElement;
        if (!grid) {
            throw new Error('Movable grid must exist before responsive initialization');
        }
        const measured = resolveMovableGridPresentation(grid, this.config.settings);
        this.#hasMeasuredLayout = measured !== null;
        const presentation = measured ?? createInitialMovableGridPresentation(this.config.settings);
        this.currentColumns = presentation.metrics.columns;
        this.collapsed = presentation.collapsed;
        this.toggleGridMode(this.collapsed);
        this.commitMetrics(presentation.metrics);
    }

    cancelDrag(): void {
        cancelMovableSectionDrag(this);
    }

    destroy(): void {
        this.longPressHandler = null;
        this.#sectionShownListener = null;
        resetMovableSectionRuntimeBindings(this);
        this.editMotion.dispose();
        this.positions.clear();
        this.columnLayouts.clear();
        this.hidden.clear();
    }

    private commitMetrics(metrics: MovableGridMetrics): void {
        const grid = this.gridElement;
        if (!grid) {
            return;
        }
        if (!movableGridMetricsEqual(this.metrics, metrics)) {
            applyMovableGridMetrics(grid, metrics, {
                updateStyles: (element, styles) => this.host.updateStyles(element, styles)
            });
        }
        this.metrics = metrics;
    }

    #readStorage(): void {
        const stored = this.storage.read();
        const columns = this.config.settings.columns;
        const document = readMovableLayoutDocument(stored.layout, this.config.isSectionId, columns);
        this.#persistable = document.supported;
        this.positions = normalizeLayout(document.sections, this.blueprints, columns);
        this.columnLayouts = document.columnLayouts;
        this.#storedHiddenIds = [...stored.hiddenSectionIds];
        this.hidden = readMovableHiddenSectionIds(stored.hiddenSectionIds, this.getSectionIds(), this.config.fixedSectionIds);
    }

    #persist(change: { layout: boolean; hidden: boolean }): void {
        if (!this.#persistable || !isPresentationOwnerMutationAllowed(this.owner)) return;
        const hiddenSectionIds = writeMovableHiddenSectionIds(this.#storedHiddenIds, this.getSectionIds(), this.hidden);
        if (change.hidden) this.#storedHiddenIds = hiddenSectionIds;
        this.storage.save({
            ...(change.layout ? { layout: writeMovableLayoutDocument(this.positions, this.columnLayouts) } : {}),
            ...(change.hidden ? { hiddenSectionIds } : {})
        });
    }

    #visibleIds(): TSectionId[] {
        return this.getSectionIds().filter((id): boolean => !this.hidden.has(id));
    }

    #resolveDisplayLayout(columns: number, collapsed: boolean): Map<TSectionId, GridPosition> {
        return resolveDisplayLayout({ positions: this.positions, columnLayouts: this.columnLayouts, visibleIds: this.#visibleIds(), columns, desktopColumns: this.config.settings.columns, collapsed });
    }

    #revealSection(id: TSectionId, section: HTMLElement): void {
        presentMovableSectionVisibility(this, section, true);
        this.#sectionShownListener?.(id, section);
    }

    #resolveSection(id: TSectionId): HTMLElement | null {
        return this.gridElement ? resolveMovableSectionElement(this.gridElement, this.config.sectionIdAttribute, id) : null;
    }
}

export { MovableSectionLayout };
