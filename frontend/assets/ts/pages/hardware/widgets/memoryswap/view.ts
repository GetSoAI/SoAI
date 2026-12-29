/* SoAI - Hardware page memory and swap rendering [frontend/assets/ts/pages/hardware/widgets/memoryswap/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { dom } from '@core/dom/dom.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { buildFragment } from '@core/dom/renderCache.ts';
import { createGaugeDial, updateGaugeDial } from '@core/ui/icons/gaugedial/dial.ts';
import { resolveGradientColor, type GradientColorStop } from '@core/ui/progressColors.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatPercent } from '@core/primitives/percent.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { MemorySwapGauge, MemorySwapMode, MemorySwapPanelHost, MemorySwapPanelSurfaces, MemorySwapProcessUsage, MemorySwapRenderModel, MemorySwapUsage } from '@pages/hardware/widgets/memoryswap/types.ts';

const MEMORY_SWAP_GAUGE_TONE_STOPS: readonly GradientColorStop[] = [
    { position: 0, token: '--hardware-memory-swap-gauge-tone' },
    { position: 90, token: '--hardware-memory-swap-gauge-tone' },
    { position: 90, token: '--status-red' },
    { position: 100, token: '--status-red' }
];
const MEMORY_SWAP_END_PERCENT = 98;

const formatMemorySwapGaugeValue = (value: number | null): string => (value === null ? i18n.t('hardware.cards.memorySwap.unavailableShort') : formatPercent(value, 0));

const createMemorySwapPanel = (host: MemorySwapPanelHost, container: HTMLElement): MemorySwapPanelSurfaces => {
    const shell = host.createElement('div', { className: 'hardware-memory-swap-shell' });
    const gauges = host.createElement('div', { className: 'hardware-memory-swap-gauges' });
    const processes = host.createElement('div', { className: 'hardware-memory-swap-processes' });
    shell.append(gauges, processes);
    container.replaceChildren(shell);
    return { shell, gauges, processes, dials: new Map<MemorySwapMode, MemorySwapGauge>() };
};

const renderMemorySwapGauges = (host: MemorySwapPanelHost, surfaces: MemorySwapPanelSurfaces, model: MemorySwapRenderModel): void => {
    for (const usage of [model.ramUsage, model.swapUsage]) renderGauge(host, surfaces, usage, model);
};

const renderMemorySwapProcesses = (host: MemorySwapPanelHost, surfaces: MemorySwapPanelSurfaces, model: MemorySwapRenderModel, reorderMotion: boolean): void => {
    surfaces.shell.classList.toggle('hardware-memory-swap-shell--ram', model.mode === 'ram');
    surfaces.shell.classList.toggle('hardware-memory-swap-shell--swap', model.mode === 'swap');
    renderProcessSection(host, surfaces.processes, model, reorderMotion);
};

const renderMemorySwapPanel = (host: MemorySwapPanelHost, surfaces: MemorySwapPanelSurfaces, model: MemorySwapRenderModel): void => {
    renderMemorySwapGauges(host, surfaces, model);
    renderMemorySwapProcesses(host, surfaces, model, true);
};

const renderGauge = (host: MemorySwapPanelHost, surfaces: MemorySwapPanelSurfaces, usage: MemorySwapUsage, model: MemorySwapRenderModel): void => {
    const gauge = surfaces.dials.get(usage.type) ?? createGauge(host, surfaces, usage);
    gauge.root.classList.toggle('is-unavailable', !usage.available);
    gauge.root.classList.toggle('is-active', usage.type === model.mode);
    gauge.root.classList.toggle('hardware-observation-stale', usage.stale === true);
    updateGaugeDial(gauge.dial, { percent: usage.percent ?? 0, value: usage.percent, color: resolveGradientColor(MEMORY_SWAP_GAUGE_TONE_STOPS, usage.percent ?? 0, 'oklch') });
    host.updateText(gauge.used, usage.usedText);
    host.updateText(gauge.total, usage.totalText);
};

const createGauge = (host: MemorySwapPanelHost, surfaces: MemorySwapPanelSurfaces, usage: MemorySwapUsage): MemorySwapGauge => {
    const root = host.createElement('div', { className: `hardware-memory-swap-gauge hardware-memory-swap-gauge--${usage.type}` });
    const dial = createGaugeDial({ label: usage.label, format: formatMemorySwapGaugeValue, endAt: MEMORY_SWAP_END_PERCENT });
    const stats = host.createElement('div', { className: 'hardware-memory-swap-stat-row' });
    const used = createStat(host, stats, i18n.t('hardware.cards.memorySwap.labels.used'));
    const total = createStat(host, stats, i18n.t('hardware.cards.memorySwap.labels.total'));
    root.append(dial.element, stats);
    surfaces.gauges.append(root);
    const gauge = { root, dial, used, total };
    surfaces.dials.set(usage.type, gauge);
    return gauge;
};

const createStat = (host: MemorySwapPanelHost, row: HTMLElement, labelText: string): HTMLElement => {
    const item = host.createElement('div', { className: 'hardware-memory-swap-stat' });
    const label = host.createElement('span', { className: 'hardware-memory-swap-stat-label' });
    const value = host.createElement('span', { className: 'hardware-memory-swap-stat-value' });
    host.updateText(label, labelText);
    value.dir = 'auto';
    item.append(label, value);
    row.append(item);
    return value;
};

const renderProcessSection = (host: MemorySwapPanelHost, section: HTMLElement, model: MemorySwapRenderModel, reorderMotion: boolean): void => {
    const header = host.createElement('div', { className: 'hardware-memory-swap-processes-header' });
    const title = host.createElement('span', { className: 'hardware-memory-swap-processes-title' });
    const metric = host.createElement('span', { className: 'hardware-memory-swap-processes-metric' });
    host.updateText(title, i18n.t('hardware.cards.memorySwap.processes.title'));
    host.updateText(metric, model.processMetricLabel);
    header.append(title, metric);
    if (model.processStatus) {
        const status = host.createElement('div', { className: 'hardware-memory-swap-status u-text-tertiary' });
        host.updateText(status, model.processStatus);
        reconcileChildNodes(section, [header, status]);
        return;
    }
    const previousRows = dom.resolveAll('.hardware-memory-swap-process-row', section);
    const orderChanged = previousRows.length !== model.processes.length || previousRows.some((row, index) => row.getAttribute('data-process-pid') !== String(model.processes[index]?.pid));
    const motion = reorderMotion && orderChanged && previousRows.length > 0 && section.ownerDocument.visibilityState === 'visible' ? captureReorderMotion(section, (row) => row.getAttribute('data-process-pid'), [], '.hardware-memory-swap-process-row') : null;
    const list = host.createElement('div', { className: 'hardware-memory-swap-process-list' });
    list.append(
        buildFragment(
            model.processes.map((row) => {
                return createProcessRow(host, row);
            })
        )
    );
    reconcileChildNodes(section, [header, list], { childKeyAttribute: 'data-process-pid' });
    motion?.play();
};

const createProcessRow = (host: MemorySwapPanelHost, row: MemorySwapProcessUsage): HTMLElement => {
    const element = host.createElement('div', { className: 'hardware-memory-swap-process-row' });
    element.dataset['processPid'] = String(row.pid);
    const meta = host.createElement('div', { className: 'hardware-memory-swap-process-meta' });
    const name = host.createElement('span', { className: 'hardware-memory-swap-process-name' });
    const value = host.createElement('span', { className: 'hardware-memory-swap-process-value' });
    name.dir = 'auto';
    value.dir = 'auto';
    host.updateText(name, row.name);
    setTooltipText(name, row.name);
    host.updateText(value, row.valueText);
    meta.append(name, value);
    const bar = host.createElement('div', { className: 'hardware-memory-swap-process-bar' });
    const fill = host.createElement('div', { className: 'hardware-memory-swap-process-fill' });
    host.setStyle(fill, '--memory-swap-process-fill-scale', String(row.percentOfMax / 100));
    bar.append(fill);
    element.append(meta, bar);
    return element;
};

export { createMemorySwapPanel, renderMemorySwapGauges, renderMemorySwapPanel, renderMemorySwapProcesses };
