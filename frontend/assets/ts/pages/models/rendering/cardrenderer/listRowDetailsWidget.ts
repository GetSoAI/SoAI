/* SoAI - Models page list row details widget [frontend/assets/ts/pages/models/rendering/cardrenderer/listRowDetailsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderCollectionListFact, renderCollectionListStatus } from '@core/uiprimitives/listTable.ts';
import { toTrustedUiHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { MODELS_ACTION_METRIC_BADGE } from '@core/models/pageActions.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import { capitalize } from '@core/primitives/text.ts';
import { isArray } from '@core/typeGuards.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import { renderAdaptiveNumber } from '@core/ui/adaptiveNumber.ts';
import { formatModelParameterStatus, formatModelRequestCount, formatModelTokenCount } from '@pages/models/rendering/cardrenderer/service.ts';
import type { ModelCardHost } from '@pages/models/rendering/cardrenderer/types.ts';

interface ListFact {
    key: string;
    label: string;
    value: string | number;
    compactValue?: string | undefined;
    clickable: boolean;
}

const renderListFact = (fact: ListFact, host: ModelCardHost): string => {
    const value = String(fact.value ?? '');
    const valueMarkup = fact.compactValue ? toTrustedUiHtml(renderAdaptiveNumber(value, fact.compactValue)) : undefined;
    return renderCollectionListFact(host.sanitizeClassName(fact.key, 'metric'), fact.label, value, fact.clickable ? MODELS_ACTION_METRIC_BADGE : null, valueMarkup);
};

const buildModelListMetrics = (model: ModelData, host: ModelCardHost): string => {
    const requestCount = formatModelRequestCount(model, host);
    const typeLabel = model.type === 'local' ? i18n.t('models.types.local') : capitalize(model.type || i18n.t('models.types.unknown'));
    const commonFacts: ListFact[] = [
        {
            key: 'PARAMETERS',
            label: i18n.t('models.metrics.parameters'),
            value: formatModelParameterStatus(model),
            clickable: true
        },
        { key: 'REQUESTS', label: i18n.t('models.metrics.requests'), value: requestCount, clickable: true },
        { key: 'TYPE', label: i18n.t('models.metrics.type'), value: typeLabel, clickable: false }
    ];

    if (model.type === 'virtual') {
        const count = isArray(model.models) ? model.models.length : model.constituents || 0;
        return [
            { key: 'STRATEGY', label: i18n.t('models.metrics.strategy'), value: host.metrics.formatStrategyLabel(model.strategy), clickable: false },
            { key: 'CONSTITUENT_MODELS', label: i18n.t('models.metrics.constituentModelsShort'), value: count || 0, clickable: false },
            { key: 'REQUESTS', label: i18n.t('models.metrics.requests'), value: requestCount, clickable: false }
        ]
            .map((fact) => renderListFact(fact, host))
            .join('');
    }

    if (host.status.isExternalProviderModel(model)) {
        const tokens = formatModelTokenCount(model, host);
        return [{ key: 'TOKENS', label: i18n.t('models.metrics.tokens'), value: tokens.fullValue, compactValue: tokens.compactValue, clickable: true }, ...commonFacts].map((fact) => renderListFact(fact, host)).join('');
    }

    return [{ key: 'MODEL_SIZE', label: i18n.t('models.metrics.modelSize'), value: formatBytes(model.sizeBytes), clickable: true }, ...commonFacts].map((fact) => renderListFact(fact, host)).join('');
};

const buildModelListStatus = (label: string, className: string, host: ModelCardHost): string => renderCollectionListStatus(label, host.sanitizeClassName(className, 'status-neutral'));

export { buildModelListMetrics, buildModelListStatus };
