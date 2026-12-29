/* SoAI - Model detail route construction [frontend/assets/ts/core/models/modelDetailRoute.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { encodeSegment } from '@core/identifiers.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { buildQueryRoute } from '@core/routing/router/queryParameters.ts';

const buildModelDetailRoute = (modelId: string, query?: Record<string, string>): string => {
    const normalized = toTrimmedString(modelId);
    if (!normalized) throw new Error('Model detail route requires a model identifier');
    return buildQueryRoute(`model/${encodeSegment(normalized)}`, query);
};

export { buildModelDetailRoute };
