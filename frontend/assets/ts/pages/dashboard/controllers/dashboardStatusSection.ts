/* SoAI - Dashboard page status section [frontend/assets/ts/pages/dashboard/controllers/dashboardStatusSection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import { resolveCheckerboardClass } from '@core/dom/checkerboardAssignment.ts';
import { narrowHTMLElement } from '@core/dom/narrowElement.ts';
import { applyTextContent } from '@core/dom/textContent.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { fitTextToWidth, type TextFitEntry } from '@core/layout/textFitting.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatLocalizedDate, formatLocalizedNumber, getListFormat, getResolvedLocalizationLocale } from '@core/localization/public.ts';
import type { ElementResizeRedrawWatcher } from '@core/layout/elementResizeRedraw.ts';
import { getMainStatusMonitor } from '@core/mainstatusmonitor/public.ts';
import { formatDuration } from '@core/primitives/duration.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { createMainStateIndicatorUI, updateMainStateIndicatorUI } from '@features/indicators/public.ts';
import type { DashboardHost } from '@core/edition/dashboardContribution.ts';
import type { DashboardLiveDataKey } from '@pages/dashboard/controllers/dashboardLiveData.ts';
import { resolveDashboardStatusMetrics } from '@pages/dashboard/mappers/statusMetricsDomain.ts';
import { buildStatusActivityCard, patchStatusActivityCard, STATUS_ACTIVITY_TICK_SLOTS, type StatusActivityCardElements, type StatusActivityCardModel, type StatusActivitySlotModel } from '@pages/dashboard/rendering/statusActivityWidget.ts';
import { STATUS_ACTIVITY_INTERVAL_MS, STATUS_ACTIVITY_SLOT_COUNT, type DashboardStatusActivitySession, type DashboardStatusActivitySeries, type DashboardStatusActivityView } from '@pages/dashboard/services/statusActivitySession.ts';

interface DashboardStatusRendererDependencies {
    host: DashboardHost;
    sizeWatcher: ElementResizeRedrawWatcher;
    activity: DashboardStatusActivitySession;
    getMetrics: () => JsonValue;
    hasData: (key: DashboardLiveDataKey) => boolean;
    getPlugins: () => readonly JsonValue[];
    getModels: () => readonly JsonValue[];
}

interface DashboardStatusTileValue {
    value: string;
    compactValue: string;
    tooltip: string;
}

interface DashboardStatusTile extends DashboardStatusTileValue {
    label: string;
}

interface DashboardStatusTileElements {
    value: HTMLElement;
    label: HTMLElement;
}

interface DashboardStatusViewElements {
    overview: HTMLElement;
    tiles: readonly DashboardStatusTileElements[];
    requests: StatusActivityCardElements;
    tokens: StatusActivityCardElements;
    mainState: HTMLElement;
}

const STATUS_VALUE_CLASS = 'status-value ui-mini-stat-strip__value';
const STATUS_VALUE_COMPACT_CLASSES: readonly string[] = ['status-value--compact', 'status-value--dense', 'status-value--tight'];
const STATUS_TILE_COUNT = 3;
const SECONDS_PER_DAY = 86_400;

const formatCompactCount = (value: number): string => formatLocalizedNumber(value, { notation: 'compact', maximumFractionDigits: 1 });
const formatCount = (value: number): string => formatLocalizedNumber(Math.round(value));
const formatLabelValue = (label: string, value: string): string => `${label}${i18n.t('charts.legend.nameValueSeparator')}${value}`;
const formatHour = (timestampMs: number): string => formatLocalizedDate(new Date(timestampMs), { hour: 'numeric', minute: '2-digit' });
const sumActivityValues = (values: readonly number[]): number => values.reduce((total, value) => total + value, 0);

const formatFullUptime = (seconds: number): string => {
    const totalMinutes = Math.floor(Math.max(0, seconds) / 60);
    const days = Math.floor(totalMinutes / 1440);
    const hours = Math.floor((totalMinutes % 1440) / 60);
    const minutes = totalMinutes % 60;
    const parts: string[] = [];
    if (days > 0) parts.push(i18n.plural('common.time.units.day.long', days, { count: formatLocalizedNumber(days) }));
    if (days > 0 || hours > 0) parts.push(i18n.plural('common.time.units.hour.long', hours, { count: formatLocalizedNumber(hours) }));
    parts.push(i18n.plural('common.time.units.minute.long', minutes, { count: formatLocalizedNumber(minutes) }));
    return getListFormat(getResolvedLocalizationLocale(), { style: 'long', type: 'unit' }).format(parts);
};

const resolveUptimeTileValue = (seconds: number): DashboardStatusTileValue => {
    const precision = seconds >= SECONDS_PER_DAY ? 3600 : 60;
    const uptime = formatDuration(Math.floor(Math.max(0, seconds) / precision) * precision, 'short');
    return { value: uptime, compactValue: uptime, tooltip: formatFullUptime(seconds) };
};

const resolveCountTileValue = (count: number): DashboardStatusTileValue => ({ value: formatCount(count), compactValue: formatCompactCount(count), tooltip: formatCount(count) });

const createTile = (label: string, tileValue: DashboardStatusTileValue | null): DashboardStatusTile => {
    if (tileValue) return { label, ...tileValue };
    const placeholder = i18n.t('common.notAvailableShort');
    return { label, value: placeholder, compactValue: placeholder, tooltip: '' };
};

const resolveActivityNote = (view: DashboardStatusActivityView, isEmpty: boolean): string => {
    if (view.state === 'loading') return i18n.t('charts.loadingState');
    if (view.state === 'unavailable') return i18n.t('charts.historyFailed');
    return isEmpty ? i18n.t('charts.emptyState') : '';
};

const resolveActivitySlots = (startMs: number, series: DashboardStatusActivitySeries, describe: (slot: number) => readonly string[], failures: readonly number[] | null): StatusActivitySlotModel[] => {
    const peak = Math.max(0, ...series.values);
    return series.values.map((value, slot) => {
        const hour = formatHour(startMs + slot * STATUS_ACTIVITY_INTERVAL_MS);
        if (!series.online[slot]) return { state: 'offline', level: 0, failureLevel: 0, tooltip: [hour, i18n.t('charts.legend.noDataLabel')].join('\n') };
        const failed = failures?.[slot] ?? 0;
        const failureLevel = failed > 0 ? Math.max(1, Math.round(Math.sqrt(failed / (failed + value)) * 10)) : 0;
        const state = value <= 0 ? 'idle' : slot === STATUS_ACTIVITY_SLOT_COUNT - 1 ? 'current' : 'complete';
        return { state, level: peak > 0 ? Math.round((value / peak) * 100) : 0, failureLevel, tooltip: [hour, ...describe(slot)].join('\n') };
    });
};

const createEmptyActivitySlots = (): StatusActivitySlotModel[] => Array.from({ length: STATUS_ACTIVITY_SLOT_COUNT }, () => ({ state: 'idle', level: 0, failureLevel: 0, tooltip: '' }));

const resolveActivityTicks = (view: DashboardStatusActivityView): string[] => STATUS_ACTIVITY_TICK_SLOTS.map((slot) => (view.state === 'ready' ? formatHour(view.startMs + slot * STATUS_ACTIVITY_INTERVAL_MS) : ''));

const resolveRequestsCard = (view: DashboardStatusActivityView): { model: StatusActivityCardModel; total: number | null } => {
    const completedLabel = i18n.t('dashboard.sections.status.completedRequests');
    const failedLabel = i18n.t('dashboard.sections.status.failedRequests');
    const ready = view.state === 'ready' ? view : null;
    const total = ready ? sumActivityValues(ready.series.completed.values) : null;
    const failed = ready ? sumActivityValues(ready.series.failed.values) : null;
    const slots = ready
        ? resolveActivitySlots(
              ready.startMs,
              ready.series.completed,
              (slot) => {
                  const slotFailed = ready.series.failed.values[slot] ?? 0;
                  const completedLine = formatLabelValue(completedLabel, formatCount(ready.series.completed.values[slot] ?? 0));
                  return slotFailed > 0 ? [completedLine, formatLabelValue(failedLabel, formatCount(slotFailed))] : [completedLine];
              },
              ready.series.failed.values
          )
        : createEmptyActivitySlots();
    return {
        total,
        model: {
            totalLabel: i18n.t('dashboard.sections.requests.title'),
            asideLabel: i18n.t('dashboard.sections.status.errors'),
            asideValue: failed === null ? i18n.t('common.notAvailableShort') : formatCompactCount(failed),
            asideTooltip: failed === null ? '' : formatLabelValue(failedLabel, formatCount(failed)),
            asideTone: 'error',
            asideVisible: failed !== null && failed > 0,
            slots,
            ticks: resolveActivityTicks(view),
            note: resolveActivityNote(view, total === 0 && failed === 0)
        }
    };
};

const resolveTokensCard = (view: DashboardStatusActivityView): { model: StatusActivityCardModel; total: number | null } => {
    const tokensLabel = i18n.t('models.metrics.tokens');
    const ready = view.state === 'ready' ? view : null;
    const values = ready?.series.tokens.values ?? [];
    const total = ready ? sumActivityValues(values) : null;
    const peak = Math.max(0, ...values);
    const peakSlot = values.indexOf(peak);
    const slots = ready ? resolveActivitySlots(ready.startMs, ready.series.tokens, (slot) => [formatLabelValue(tokensLabel, formatCount(values[slot] ?? 0))], null) : createEmptyActivitySlots();
    return {
        total,
        model: {
            totalLabel: tokensLabel,
            asideLabel: i18n.t('hardware.cards.network.summary.peakLabel'),
            asideValue: ready ? formatCompactCount(peak) : i18n.t('common.notAvailableShort'),
            asideTooltip: ready && peak > 0 ? [formatHour(ready.startMs + peakSlot * STATUS_ACTIVITY_INTERVAL_MS), formatLabelValue(tokensLabel, formatCount(peak))].join('\n') : '',
            asideTone: 'tertiary',
            asideVisible: true,
            slots,
            ticks: resolveActivityTicks(view),
            note: resolveActivityNote(view, total === 0)
        }
    };
};

const createDashboardStatusSectionRenderer = (dependencies: DashboardStatusRendererDependencies): (() => void) => {
    const host = dependencies.host;
    let viewElements: DashboardStatusViewElements | null = null;

    const buildView = (currentMainState: string): DashboardStatusViewElements => {
        const overview = narrowHTMLElement(host.createElement('div', { className: 'status-overview' }), 'status overview wrapper');
        const strip = narrowHTMLElement(host.createElement('div', { className: 'status-stat-strip ui-mini-stat-strip' }), 'status stat strip');
        const tiles = Array.from({ length: STATUS_TILE_COUNT }, (_unusedValue, index): DashboardStatusTileElements => {
            const tile = narrowHTMLElement(host.createElement('div', { className: `status-item ui-mini-stat-strip__card ${resolveCheckerboardClass(index)}` }), 'status tile');
            const value = narrowHTMLElement(host.createElement('span', { className: STATUS_VALUE_CLASS }), 'status value');
            value.dir = 'auto';
            const label = narrowHTMLElement(host.createElement('span', { className: 'ui-mini-stat-strip__label' }), 'status label');
            tile.append(value, label);
            strip.append(tile);
            return { value, label };
        });
        const requests = buildStatusActivityCard(host, 'requests', resolveCheckerboardClass(STATUS_TILE_COUNT), STATUS_ACTIVITY_SLOT_COUNT);
        const tokens = buildStatusActivityCard(host, 'tokens', resolveCheckerboardClass(STATUS_TILE_COUNT + 1), STATUS_ACTIVITY_SLOT_COUNT);
        const mainState = createMainStateIndicatorUI(currentMainState, { variant: 'dashboard' });
        mainState.id = 'status-main-state';
        overview.append(strip, requests.root, tokens.root, mainState);
        return { overview, tiles, requests, tokens, mainState };
    };

    const syncStatusLineColor = (mainState: HTMLElement): void => {
        const statusLine = host.optionalHTMLElement('#dashboard-status-status');
        if (statusLine) {
            syncAttributeValue(statusLine, 'data-color', mainState.dataset['color'] ?? 'grey');
        }
    };

    return (): void => {
        const contentElement = narrowHTMLElement(host.requireUI('dashboard-status-content'), 'Dashboard status content');
        const currentMainState = getMainStatusMonitor().getCurrentState();
        const statusMetrics = resolveDashboardStatusMetrics(dependencies.getMetrics(), dependencies.getPlugins().length, dependencies.getModels().length);
        const hasMetrics = dependencies.hasData('metrics');
        const activityView: DashboardStatusActivityView = hasMetrics ? dependencies.activity.resolve({ completed: statusMetrics.completedRequests, failed: statusMetrics.failedRequests, tokens: statusMetrics.totalTokens }, statusMetrics.sessionStartMs) : { state: 'loading' };
        if (!viewElements || !contentElement.contains(viewElements.overview)) {
            viewElements = buildView(currentMainState);
            host.replaceElementContent(contentElement, viewElements.overview, { escape: false });
            host.flushDOMUpdates();
        } else {
            updateMainStateIndicatorUI(viewElements.mainState, currentMainState);
        }
        const elements = viewElements;
        const tiles: readonly DashboardStatusTile[] = [createTile(i18n.t('dashboard.sections.plugins.title'), dependencies.hasData('plugins') ? resolveCountTileValue(statusMetrics.installedPlugins) : null), createTile(i18n.t('dashboard.sections.models.title'), dependencies.hasData('models') ? resolveCountTileValue(statusMetrics.installedModels) : null), createTile(i18n.t('dashboard.sections.status.uptime'), hasMetrics ? resolveUptimeTileValue(statusMetrics.uptimeSeconds) : null)];
        const requests = resolveRequestsCard(activityView);
        const tokens = resolveTokensCard(activityView);
        patchStatusActivityCard(elements.requests, requests.model);
        patchStatusActivityCard(elements.tokens, tokens.model);
        const entries: TextFitEntry[] = elements.tiles.map((tileElements, index) => {
            const tile = tiles[index];
            if (!tile) throw new Error('Dashboard status tile missing during render');
            applyTextContent(tileElements.label, tile.label);
            setTooltipText(tileElements.value, tile.tooltip);
            return { element: tileElements.value, fullValue: tile.value, compactValue: tile.compactValue, className: STATUS_VALUE_CLASS };
        });
        const placeholder = i18n.t('common.notAvailableShort');
        for (const { card, activity } of [
            { card: elements.requests, activity: requests },
            { card: elements.tokens, activity: tokens }
        ]) {
            setTooltipText(card.totalValue, activity.total === null ? '' : formatCount(activity.total));
            entries.push({ element: card.totalValue, fullValue: activity.total === null ? placeholder : formatCount(activity.total), compactValue: activity.total === null ? placeholder : formatCompactCount(activity.total), className: STATUS_VALUE_CLASS, compactClasses: STATUS_VALUE_COMPACT_CLASSES }, { element: card.asideValue, fullValue: activity.model.asideValue, compactValue: activity.model.asideValue, className: STATUS_VALUE_CLASS, compactClasses: STATUS_VALUE_COMPACT_CLASSES });
        }
        const fitValues = (): void => fitTextToWidth(entries, { layoutChanged: true, context: getResolvedLocalizationLocale() });
        fitTextToWidth(entries, { context: getResolvedLocalizationLocale() });
        dependencies.sizeWatcher.observe(elements.overview, fitValues);
        syncStatusLineColor(elements.mainState);
    };
};

export { createDashboardStatusSectionRenderer };
