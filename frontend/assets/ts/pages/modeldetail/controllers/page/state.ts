/* SoAI - Model detail page control layer state [frontend/assets/ts/pages/modeldetail/controllers/page/state.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { updateAdaptiveCount } from '@core/ui/adaptiveNumber.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { resolveModelAlias, resolveModelPluginName } from '@core/models/modelIdentity.ts';
import { CSS_CLASSES } from '@core/cssConstants.ts';
import { checkerboardService } from '@core/dom/dom.ts';
import { i18n } from '@core/i18n/index.ts';
import { isPluginStopEligibleStatus, PLUGIN_STATUS_PERSISTENT_READY, resolvePluginStatusFromRecord } from '@core/state/pluginStatus.ts';
import { applyHeaderStatsLayout } from '@core/headerStatsLayout.ts';
import { HEADER_STAT_CARD_SELECTOR, HEADER_STAT_CARD_SUPPRESSED_CLASS, resolveHeaderStatCard, setHeaderStatCardSuppressed } from '@core/routing/pages/basepagelayout/headerStats.ts';
import { applyPageHeaderTitleDisplay } from '@core/routing/pages/basepagelayout/pageHeaderTitle.ts';
import { isNullOrUndefined, isObject, isString } from '@core/typeGuards.ts';
import type { ModelRecord } from '@core/types/modelTypes.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { SUPPRESSIBLE_SUMMARY_IDS } from '@pages/modeldetail/rendering/layout/constants.ts';
import { extractCleanModelIdentifier, formatModelDetailPluginName, formatModelDetailTypeLabel } from '@pages/modeldetail/formatting/modelDetailFormatting.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';

interface ModelDetailStateHost extends PageDomOwnerHost {
    model: ModelRecord | null;
    pluginCollectionSnapshot: JsonValue[];
    getModelDisplayName: () => string;
    getModelSourceModelId: () => string | undefined;
}

const setModelDetailInfo = (host: PageDomOwnerHost, id: string, value: JsonValue | null | undefined, format: (input: JsonValue | null | undefined) => string | null = (input: JsonValue | null | undefined) => (isNullOrUndefined(input) || input === '' ? null : String(input))): void => {
    const element = host.pageDom.optional(id);
    const formatted = format(value);
    const hasValue = isString(formatted) && formatted.length > 0;
    if (!element) {
        return;
    }
    const statCard = resolveHeaderStatCard(element);
    if (statCard) {
        if (typeof value === 'number' && (id === 'modeldetail-total-requests' || id === 'modeldetail-tokens-generated')) {
            updateAdaptiveCount(element, value, i18n.formatNumber(value));
            return;
        }
        if (!SUPPRESSIBLE_SUMMARY_IDS.has(id)) {
            host.pageDom.updateText(element, hasValue ? formatted : i18n.t('common.notAvailableShort'));
            return;
        }
        if (hasValue) {
            host.pageDom.updateText(element, formatted);
        }
        if (statCard.classList.contains(HEADER_STAT_CARD_SUPPRESSED_CLASS) === hasValue) {
            setHeaderStatCardSuppressed(host, element, !hasValue);
            const container = statCard.closest('.ui-page-header-stats');
            if (container instanceof HTMLElement) {
                applyHeaderStatsLayout(container);
                checkerboardService.updateCheckerboard(container, HEADER_STAT_CARD_SELECTOR);
            }
        }
        return;
    }
    const item = element.closest('.modeldetail-fact');
    if (item) {
        host.pageDom.toggleClass(item, CSS_CLASSES.HIDDEN, !hasValue);
    }
    if (hasValue) {
        host.pageDom.updateText(element, formatted);
        if (element instanceof HTMLElement && element.dataset['factTooltip'] === 'true') {
            host.pageDom.updateAttribute(element, 'data-tooltip', formatted);
        }
    }
};

const getModelDetailDisplayName = (model: ModelRecord | null): string => {
    return model ? resolveModelAlias(model) || model.displayName || model.name || model.id || model.sourceModelId || model.modelId || '' : '';
};

const getModelDetailSourceModelId = (model: ModelRecord | null): string | undefined => {
    return model?.sourceModelId;
};

const getModelDetailPluginName = (model: ModelRecord | null): string => {
    return model ? resolveModelPluginName(model) : '';
};

const findModelDetailPluginEntry = (plugins: JsonValue[], pluginName: string): JsonObject | null => {
    const key = pluginName.trim().toLowerCase();
    if (!key) {
        return null;
    }
    const match = plugins.find((entry: JsonValue) => {
        if (!isObject(entry)) {
            return false;
        }
        const name = entry['name'];
        return isString(name) && name.toLowerCase() === key;
    });
    if (!match) {
        return null;
    }
    if (!isObject(match)) {
        throw new TypeError('Plugin collection entry must be an object');
    }
    return match;
};

const findModelDetailPluginRecord = (host: Pick<ModelDetailStateHost, 'pluginCollectionSnapshot'>, pluginName: string, plugins: JsonValue[] | null = null): PluginRecord | null => {
    return findModelDetailPluginEntry(plugins ?? host.pluginCollectionSnapshot, pluginName);
};

const getModelDetailPluginStatus = (model: ModelRecord | null, plugins: JsonValue[]): string | null => {
    if (!model) {
        return null;
    }
    const pluginEntry = findModelDetailPluginEntry(plugins, getModelDetailPluginName(model));
    if (pluginEntry) {
        return resolvePluginStatusFromRecord(pluginEntry);
    }
    return model.pluginStatus ?? model.state ?? model.status ?? model.newState ?? null;
};

const isModelDetailPluginPersistent = (model: ModelRecord | null, plugins: JsonValue[]): boolean => {
    if (!model) {
        return false;
    }
    return findModelDetailPluginEntry(plugins, getModelDetailPluginName(model))?.['isPersistent'] === true || getModelDetailPluginStatus(model, plugins) === PLUGIN_STATUS_PERSISTENT_READY;
};

const canStopModelDetailPlugin = (model: ModelRecord | null, plugins: JsonValue[]): boolean => {
    return model !== null && model.type !== 'virtual' && !isModelDetailPluginPersistent(model, plugins) && isPluginStopEligibleStatus(getModelDetailPluginStatus(model, plugins) ?? '');
};

const updateModelDetailHeaderTitle = (host: ModelDetailStateHost): void => {
    const titleElement = host.pageDom.optionalHTMLElement('.page-header-title');
    if (!titleElement || !host.model) {
        return;
    }
    const displayName = host.getModelDisplayName();
    const hasAlias = host.model.hasAlias ?? (host.model.alias || host.model.displayName);
    applyPageHeaderTitleDisplay(titleElement, hasAlias ? displayName : extractCleanModelIdentifier(host.getModelSourceModelId()) || displayName);
};

const updateModelDetailHeaderDescription = (host: ModelDetailStateHost): void => {
    const descriptionElement = host.pageDom.optionalHTMLElement('.page-header-description');
    if (!descriptionElement || !host.model) {
        return;
    }
    const pluginName = getModelDetailPluginName(host.model);
    const pluginLabel = pluginName ? formatModelDetailPluginName(findModelDetailPluginRecord(host, pluginName), pluginName) : '';
    host.pageDom.updateText(descriptionElement, [pluginLabel, formatModelDetailTypeLabel(host.model)].filter(Boolean).join(' · '));
};

const updateModelDetailHeaderInfo = (host: ModelDetailStateHost): void => {
    updateModelDetailHeaderTitle(host);
    updateModelDetailHeaderDescription(host);
};

export { canStopModelDetailPlugin, findModelDetailPluginRecord, getModelDetailDisplayName, getModelDetailPluginName, getModelDetailPluginStatus, getModelDetailSourceModelId, isModelDetailPluginPersistent, setModelDetailInfo, updateModelDetailHeaderDescription, updateModelDetailHeaderInfo, updateModelDetailHeaderTitle };
export type { ModelDetailStateHost };
