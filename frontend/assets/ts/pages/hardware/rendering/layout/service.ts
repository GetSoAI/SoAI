/* SoAI - Hardware page layout service [frontend/assets/ts/pages/hardware/rendering/layout/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderSortableTableHeader } from '@core/uiprimitives/listTable.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import type { MovableSectionLayoutConfig } from '@core/routing/pages/movablesections/types.ts';
import { joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';
import { createOverflowNavButtonMarkup } from '@core/ui/controls/OverflowNav.ts';
import { renderSectionButton } from '@core/ui/sectionButton.ts';
import { HARDWARE_ACTION_WIDGET_LAYOUT_TOGGLE, HARDWARE_ACTION_MEMORY_SWAP_TOGGLE } from '@pages/hardware/actions.ts';
import { HARDWARE_GRID_SETTINGS } from '@pages/hardware/rendering/layout/constants.ts';
import type { HardwareLayoutPermissions, HardwarePanelBlueprint, HardwarePanelId } from '@pages/hardware/rendering/layout/types.ts';

const HARDWARE_STANDARD_PANEL_SPAN = 4;
const HARDWARE_HISTORY_PANEL_SPAN = 4;
const HARDWARE_GPU_CONTROLS_PANEL_SPAN = 6;

const isHardwarePanelId = (value: string): value is HardwarePanelId => {
    switch (value) {
        case 'widgets':
        case 'history':
        case 'gpuControls':
        case 'processes':
        case 'network':
        case 'storage':
        case 'memorySwap':
            return true;
        default:
            return false;
    }
};

const resolveHardwareSectionTitle = (sectionId: HardwarePanelId): string => {
    switch (sectionId) {
        case 'widgets':
            return i18n.t('hardware.widgets.title');
        case 'history':
            return i18n.t('hardware.cards.history.title');
        case 'gpuControls':
            return i18n.t('hardware.cards.gpu.controlsPanelTitle');
        case 'processes':
            return i18n.t('hardware.cards.processes.title');
        case 'network':
            return i18n.t('hardware.cards.network.title');
        case 'storage':
            return i18n.t('hardware.cards.storage.title');
        case 'memorySwap':
            return i18n.t('hardware.cards.memorySwap.title');
    }
    const unhandledSectionId: never = sectionId;
    return unhandledSectionId;
};

const createHardwareMovableLayoutConfig = (): MovableSectionLayoutConfig<HardwarePanelId> => ({
    logLabel: 'HardwareLayout',
    gridSelector: '#hardware-grid',
    sectionSelector: '.hardware-section',
    sectionClassName: 'card metrics-panel ui-analytics-section hardware-section movable-section',
    sectionIdAttribute: 'data-section-id',
    dragHandleSelector: '[data-section-handle]',
    invalidDragSelector: '.section-controls',
    settings: HARDWARE_GRID_SETTINGS,
    isSectionId: isHardwarePanelId,
    fixedSectionIds: new Set<HardwarePanelId>(),
    resolveTitle: resolveHardwareSectionTitle,
    resolveSubtitle: () => ''
});

const renderOverflowButton = (direction: 'left' | 'right', modifier: string): string =>
    createOverflowNavButtonMarkup({
        direction,
        className: `hardware-overflow-nav hardware-overflow-nav--${direction} ui-icon-button ${modifier}`,
        iconName: direction === 'left' ? 'chevron-left' : 'chevron-right',
        iconOptions: { size: 20, strokeWidth: 1.5 }
    });

const renderHardwareWidgetContent = (): TrustedHtml => {
    const left = renderOverflowButton('left', 'hardware-overflow-nav--widgets-control');
    const right = renderOverflowButton('right', 'hardware-overflow-nav--widgets-control');
    return uiHtml`<div class="hardware-overflow-row-wrapper hardware-overflow-row-wrapper--widgets">${toTrustedUiHtml(left)}<div class="hardware-widgets-container" id="hardwareWidgetsContainer" data-card-content></div>${toTrustedUiHtml(right)}</div>`;
};

const renderHardwareGpuContent = (): TrustedHtml => {
    const left = renderOverflowButton('left', 'hardware-overflow-nav--gpu-control');
    const right = renderOverflowButton('right', 'hardware-overflow-nav--gpu-control');
    return uiHtml`<div class="hardware-overflow-row-wrapper hardware-overflow-row-wrapper--gpu">${toTrustedUiHtml(left)}<div class="gpu-controls-container" id="gpu-controls-container" data-card-content></div>${toTrustedUiHtml(right)}</div>`;
};

const renderHardwareProcessesContent = (): TrustedHtml => {
    const columns = [
        { column: 'name', label: i18n.t('hardware.cards.processes.tableHeaders.process') },
        { column: 'pid', label: i18n.t('hardware.cards.processes.tableHeaders.pid') },
        { column: 'cpu', label: i18n.t('hardware.cards.processes.tableHeaders.cpu') },
        { column: 'memory', label: i18n.t('hardware.cards.processes.tableHeaders.memory') },
        { column: 'runtime', label: i18n.t('hardware.cards.processes.tableHeaders.runtime') }
    ];
    const headers = joinUiHtml(columns.map((column) => renderSortableTableHeader({ ...column, action: 'hardware.process.sort' })));
    return uiHtml`<div class="metrics-card-content metrics-card-content--table data-table-wrapper ui-recessed-table hardware-process-table-wrapper has-scroll" data-card-content><table class="table table-hover table-compact" id="hardwareProcessTable" data-presence-control><thead class="hardware-process-table-head"><tr>${headers}</tr></thead><tbody id="hardwareProcessTableBody" data-presence-control><tr><td colspan="5" class="u-text-center u-text-tertiary">${i18n.t('hardware.processes.awaiting')}</td></tr></tbody></table></div>`;
};

const renderHardwareMemorySwapContent = (): TrustedHtml => {
    return uiHtml`<div class="hardware-card-content hardware-memory-swap-content ui-recessed-surface" id="hardwareMemorySwapContent" data-card-content data-action="${HARDWARE_ACTION_MEMORY_SWAP_TOGGLE}"><div class="hardware-memory-swap-placeholder"><span>${i18n.t('hardware.cards.memorySwap.states.awaitingSnapshot')}</span></div></div>`;
};

const createHardwarePanelBlueprints = (permissions: HardwareLayoutPermissions): Map<HardwarePanelId, HardwarePanelBlueprint> => {
    const widgetsRow = HARDWARE_STANDARD_PANEL_SPAN;
    const widgetsWidth = permissions.canViewProcesses ? 2 : 3;
    const storageColumn = permissions.canViewProcesses ? 2 : 1;
    const memorySwapRow = permissions.canViewProcesses ? widgetsRow : 0;
    const historyPanelRow = widgetsRow + HARDWARE_STANDARD_PANEL_SPAN;
    const gpuControlsPanelRow = historyPanelRow + HARDWARE_HISTORY_PANEL_SPAN;
    const blueprints = new Map<HardwarePanelId, HardwarePanelBlueprint>();
    blueprints.set('widgets', {
        rootId: 'hardware-widgets-section',
        className: 'hardware-widgets-section ui-recessed-section',
        layout: { x: 0, y: widgetsRow, width: widgetsWidth, height: HARDWARE_STANDARD_PANEL_SPAN },
        showSubtitle: false,
        controls: () => {
            const label = i18n.t('hardware.widgets.compact');
            const icon = uiHtml`<span class="hardware-widget-layout-dots" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span><span></span></span>`;
            return renderSectionButton({ id: 'hardwareWidgetLayoutToggle', action: HARDWARE_ACTION_WIDGET_LAYOUT_TOGGLE, label, icon, pressed: false });
        },
        content: renderHardwareWidgetContent()
    });
    blueprints.set('history', {
        rootId: 'hardwareChartCard',
        className: 'history-chart-card',
        layout: { x: 0, y: historyPanelRow, width: 3, height: HARDWARE_HISTORY_PANEL_SPAN },
        showSubtitle: false,
        controls: () => uiHtml`<div id="hardwareChartFilters"></div>`,
        content: uiHtml`<div class="history-chart-shell" data-card-content id="hardwareHistoryChart"></div>`
    });
    if (permissions.canTuneGpu) {
        blueprints.set('gpuControls', {
            rootId: 'gpu-control-section',
            className: 'gpu-control-section ui-recessed-section',
            layout: { x: 0, y: gpuControlsPanelRow, width: 3, height: HARDWARE_GPU_CONTROLS_PANEL_SPAN },
            showSubtitle: false,
            controls: () => uiHtml`<span class="u-text-tertiary">${i18n.t('hardware.cards.gpu.controlsPanelWarning')}</span>`,
            content: renderHardwareGpuContent()
        });
    }
    if (permissions.canViewProcesses) {
        blueprints.set('processes', {
            rootId: 'hardware-process-card',
            className: 'hardware-process-card',
            layout: { x: 1, y: 0, width: 1, height: HARDWARE_STANDARD_PANEL_SPAN },
            showSubtitle: false,
            controls: () => uiHtml`<span class="u-text-tertiary" id="hardwareProcessSummary">${i18n.t('hardware.processes.collecting')}</span>`,
            content: renderHardwareProcessesContent()
        });
    }
    blueprints.set('network', {
        rootId: 'hardware-network-card',
        className: 'hardware-network-card',
        layout: { x: 0, y: 0, width: 1, height: HARDWARE_STANDARD_PANEL_SPAN },
        showSubtitle: false,
        controls: () => uiHtml`<span class="u-text-tertiary" id="hardwareNetworkSummary">${i18n.t('hardware.common.detecting')}</span>`,
        content: uiHtml`<div class="hardware-card-content hardware-network-content" id="hardwareNetworkContent" data-card-content><div class="hardware-network-placeholder"><span>${i18n.t('hardware.cards.network.waiting')}</span></div></div>`
    });
    blueprints.set('storage', {
        rootId: 'hardware-storage-card',
        className: 'hardware-storage-card',
        layout: { x: storageColumn, y: 0, width: 1, height: HARDWARE_STANDARD_PANEL_SPAN },
        showSubtitle: false,
        controls: () => uiHtml`<span class="u-text-tertiary" id="hardwareStorageSummary">${i18n.t('hardware.common.detecting')}</span>`,
        content: uiHtml`<div class="hardware-card-content hardware-storage-content" id="hardwareStorageContent" data-card-content><div class="hardware-storage-placeholder"><span>${i18n.t('hardware.cards.storage.waiting')}</span></div></div>`
    });
    blueprints.set('memorySwap', {
        rootId: 'hardware-memory-swap-card',
        className: 'hardware-memory-swap-card',
        layout: { x: 2, y: memorySwapRow, width: 1, height: HARDWARE_STANDARD_PANEL_SPAN },
        showSubtitle: false,
        controls: () => renderSectionButton({ id: 'hardwareMemorySwapToggle', action: HARDWARE_ACTION_MEMORY_SWAP_TOGGLE, label: i18n.t('hardware.cards.memorySwap.actions.showSwap'), icon: 'request-distribution-source', pressed: false }),
        content: renderHardwareMemorySwapContent()
    });
    return blueprints;
};

export { createHardwareMovableLayoutConfig, createHardwarePanelBlueprints, isHardwarePanelId };
