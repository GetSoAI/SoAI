/* SoAI - Metrics page widgets service [frontend/assets/ts/pages/metrics/widgets/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { securityApi, toTrustedTableBodyHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { getCurrentLocale } from '@core/languageservice/service.ts';
import { getCollator } from '@core/localization/intlCache.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { resolvePluginStatusFromRecord } from '@core/state/pluginStatus.ts';
import { isFiniteNumber } from '@core/typeGuards.ts';
import { readRuntimeFiniteNumberOrFallbackValue } from '@core/types/numberCoercionReaders.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { renderMetricsTableNumber, renderMetricsTableStateRow } from '@pages/metrics/rendering/layout/service.ts';
import type { PluginHealthRow } from '@pages/metrics/types.ts';
import { updateModelTableSortIndicators, updatePluginHealthSortIndicators, updateMetricsTableRows } from '@pages/metrics/widgets/effects.ts';
import { createPluginMetricLookup, resolvePluginName, resolvePluginRequestCount, resolvePluginTokenCount, type PluginMetricLookup } from '@pages/metrics/widgets/mappers.ts';
import type { MetricsPageWidgetHost } from '@pages/metrics/widgets/types.ts';

const sortPluginHealthRows = (host: MetricsPageWidgetHost, rows: PluginHealthRow[]): PluginHealthRow[] => {
    const column = host.state.pluginHealthSortColumn || 'name';
    const direction = host.state.pluginHealthSortDirection === 'desc' ? -1 : 1;
    const nameCollator = getCollator(getCurrentLocale(), { sensitivity: 'base' });
    const statusCollator = getCollator(getCurrentLocale(), { sensitivity: 'base', numeric: true });
    return [...rows].sort((firstValue, secondValue) => {
        if (column === 'status') {
            const statusComparison = statusCollator.compare(firstValue.statusLabel, secondValue.statusLabel);
            if (statusComparison !== 0) {
                return direction * statusComparison;
            }
            return direction * nameCollator.compare(firstValue.name, secondValue.name);
        }
        if (column === 'requests') {
            const requestComparison = firstValue.requests - secondValue.requests;
            if (requestComparison !== 0) {
                return direction * requestComparison;
            }
            return direction * nameCollator.compare(firstValue.name, secondValue.name);
        }
        if (column === 'tokens') {
            const tokenComparison = firstValue.tokens - secondValue.tokens;
            if (tokenComparison !== 0) {
                return direction * tokenComparison;
            }
            return direction * nameCollator.compare(firstValue.name, secondValue.name);
        }
        return direction * nameCollator.compare(firstValue.name, secondValue.name);
    });
};

const sortModelTableRows = (
    host: MetricsPageWidgetHost,
    rows: Array<{
        modelId: string;
        displayName: string;
        tokens: number;
        statusLabel: string;
        requests: number;
    }>
): typeof rows => {
    const column = host.state.modelTableSortColumn || 'requests';
    const direction = host.state.modelTableSortDirection === 'asc' ? 1 : -1;
    const collator = getCollator(getCurrentLocale(), { sensitivity: 'base', numeric: true });
    const compareText = (firstValue: string, secondValue: string): number => collator.compare(firstValue, secondValue);
    return [...rows].sort((firstValue, secondValue) => {
        switch (column) {
            case 'model':
                return direction * compareText(firstValue.displayName, secondValue.displayName);
            case 'tokens': {
                const tokenComparison = firstValue.tokens - secondValue.tokens;
                return tokenComparison !== 0 ? direction * tokenComparison : compareText(firstValue.displayName, secondValue.displayName);
            }
            case 'status': {
                const statusComparison = compareText(firstValue.statusLabel, secondValue.statusLabel);
                return statusComparison !== 0 ? direction * statusComparison : compareText(firstValue.displayName, secondValue.displayName);
            }
            case 'requests':
            default: {
                const requestComparison = firstValue.requests - secondValue.requests;
                return requestComparison !== 0 ? direction * requestComparison : compareText(firstValue.displayName, secondValue.displayName);
            }
        }
    });
};

const renderPluginHealthPlaceholder = (host: MetricsPageWidgetHost, bodyElement: HTMLElement): void => {
    updateMetricsTableRows(host, bodyElement, renderMetricsTableStateRow(i18n.t('metrics.plugin_health.noPluginsInstalled'), 4));
};

const renderPluginHealthRows = (host: MetricsPageWidgetHost, bodyElement: HTMLElement, rows: PluginHealthRow[]): void => {
    const sortedRows = sortPluginHealthRows(host, rows);
    const markup = toTrustedTableBodyHtml(
        sortedRows
            .map((row) => {
                return `<tr data-metrics-row-key="${securityApi.escapeAttribute(row.name)}"><td dir="auto">${row.name}</td><td>${renderMetricsTableNumber(row.requestsLabel).html}</td><td>${renderMetricsTableNumber(row.tokensLabel).html}</td><td><div class="plugin-status">${row.badge.html}</div></td></tr>`;
            })
            .join('')
    );
    updateMetricsTableRows(host, bodyElement, markup);
};

const createPluginHealthRow = (host: MetricsPageWidgetHost, plugin: JsonObject, status: string, lookup: PluginMetricLookup): PluginHealthRow => {
    const description = host.owners.stateManager.status.getDescription(status);
    const badgeLabel = host.owners.services.sanitizeText(description);
    const badgeClass = host.owners.stateManager.status.getCollectionBadgeClass(status);
    const requests = resolvePluginRequestCount(host.state.currentMetrics, plugin, lookup);
    const tokens = resolvePluginTokenCount(host.state.currentMetrics, plugin, lookup);
    return {
        name: host.owners.services.sanitizeText(resolvePluginName(plugin)),
        requests,
        requestsLabel: host.metricsServices.metricsFormatter.number(requests),
        tokens,
        tokensLabel: host.metricsServices.metricsFormatter.number(tokens),
        status,
        statusLabel: badgeLabel,
        badge: uiHtml`<span class="ui-status-badge ${badgeClass}">${badgeLabel}</span>`
    };
};

const collectMetricPluginRows = (host: MetricsPageWidgetHost, lookup: PluginMetricLookup): PluginHealthRow[] => {
    const pluginMetrics = lookup.readMap(host.state.currentMetrics?.plugins);
    if (!pluginMetrics) {
        return [];
    }
    return Object.keys(pluginMetrics)
        .filter((pluginName) => pluginName.trim())
        .map((pluginName) => {
            const plugin: JsonObject = { name: pluginName };
            return createPluginHealthRow(host, plugin, host.owners.stateManager.status.normalizeStatus('unknown'), lookup);
        });
};

const updatePluginHealth = (host: MetricsPageWidgetHost): void => {
    const countElement = host.operations.getCachedUI('pluginHealthCount');
    const bodyElement = host.operations.getCachedUI('pluginHealthBody');
    if (!countElement || !bodyElement) {
        return;
    }
    const lookup = createPluginMetricLookup();
    const rows = host.state.currentPlugins
        ? host.state.currentPlugins.filter(isJsonObject).map((plugin) => {
              const status = resolvePluginStatusFromRecord(plugin, (value: JsonValue): string => host.owners.stateManager.status.normalizeStatus(value));
              return createPluginHealthRow(host, plugin, status, lookup);
          })
        : collectMetricPluginRows(host, lookup);
    host.owners.pageElements.setValue('pluginHealthCount', i18n.plural('metrics.plugin_health.count', rows.length, { count: rows.length }));
    if (rows.length === 0) {
        renderPluginHealthPlaceholder(host, bodyElement);
        return;
    }
    renderPluginHealthRows(host, bodyElement, rows);
    const table = host.operations.getCachedUI('pluginHealthList');
    if (table) {
        updatePluginHealthSortIndicators(host);
    }
};

const updateModelTable = (host: MetricsPageWidgetHost): void => {
    const bodyElement = host.operations.getCachedUI('modelStatsBody');
    const countElement = host.operations.getCachedUI('modelUsageCount');
    if (!bodyElement || !host.state.currentMetrics) {
        return;
    }
    const { billing, director } = host.state.currentMetrics;
    const tokensByModel = billing?.tokensByModel ?? {};
    const requestsByModel = director?.requestsByModel ?? {};
    const requestsByVirtualModel = director?.requestsByVirtualModel ?? {};
    const models = [...new Set([...Object.keys(tokensByModel), ...Object.keys(requestsByModel), ...Object.keys(requestsByVirtualModel)])];
    const availableModels = isFiniteNumber(host.state.currentMetrics.models?.available) ? host.state.currentMetrics.models.available : models.length;
    if (countElement) {
        host.owners.pageElements.setValue('modelUsageCount', i18n.plural('metrics.modelTable.count', availableModels, { count: availableModels }));
    }
    type ModelTableRow = {
        modelId: string;
        displayName: string;
        tokens: number;
        statusLabel: string;
        requests: number;
    };
    if (models.length === 0) {
        updateMetricsTableRows(host, bodyElement, renderMetricsTableStateRow(i18n.t('metrics.modelTable.noData'), 4));
    } else {
        const rowsData: ModelTableRow[] = models.map((modelId) => {
            const requests = readRuntimeFiniteNumberOrFallbackValue(requestsByModel[modelId], 0) + readRuntimeFiniteNumberOrFallbackValue(requestsByVirtualModel[modelId], 0);
            const tokens = readRuntimeFiniteNumberOrFallbackValue(tokensByModel[modelId], 0);
            const displayName = modelId.split('/').pop() || modelId;
            const isActive = requests > 0;
            const statusLabel = isActive ? i18n.t('metrics.modelTable.statusActive') : i18n.t('metrics.modelTable.statusIdle');
            return { modelId, displayName, requests, tokens, statusLabel };
        });
        const sortedRowsData = sortModelTableRows(host, rowsData);

        const tableMarkup = toTrustedTableBodyHtml(
            sortedRowsData
                .map((row) => {
                    const requestsLabel = host.metricsServices.metricsFormatter.number(row.requests);
                    const tokensLabel = host.metricsServices.metricsFormatter.number(row.tokens);
                    const displayLabel = host.owners.services.sanitizeText(row.displayName);
                    const statusLabel = host.owners.services.sanitizeText(row.statusLabel);
                    return `<tr data-metrics-row-key="${securityApi.escapeAttribute(row.modelId)}"><td dir="auto">${displayLabel}</td><td>${renderMetricsTableNumber(requestsLabel).html}</td><td>${renderMetricsTableNumber(tokensLabel).html}</td><td>${statusLabel}</td></tr>`;
                })
                .join('')
        );
        updateMetricsTableRows(host, bodyElement, tableMarkup);
    }
    const table = host.operations.getCachedUI('modelStatsTable');
    if (table) {
        updateModelTableSortIndicators(host);
    }
};

export { updateModelTable, updatePluginHealth };
