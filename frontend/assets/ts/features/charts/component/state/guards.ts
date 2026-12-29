/* SoAI - Charts feature state validation [frontend/assets/ts/features/charts/component/state/guards.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasFunctionProperty, isObject } from '@core/typeGuards.ts';
import { resolveKernelService } from '@core/runtime/runtimeContext.ts';

import type { ChartStorageService } from '@features/charts/component/state/types.ts';

const isChartStorageService = <T>(value: T): value is T & ChartStorageService => isObject(value) && hasFunctionProperty(value, 'getChartColorMode') && hasFunctionProperty(value, 'getChartStaticColor');

const requireChartStorageService = (): ChartStorageService => {
    const candidate = resolveKernelService('core.storage');
    if (!isChartStorageService(candidate)) {
        throw new Error('ChartComponent requires core.storage.getChartColorMode/getChartStaticColor');
    }
    return candidate;
};

export { isChartStorageService, requireChartStorageService };
