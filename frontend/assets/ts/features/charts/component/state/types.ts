/* SoAI - Charts feature state contracts [frontend/assets/ts/features/charts/component/state/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ChartOptions } from '@features/charts/chartTypes.ts';

export interface ChartStorageService {
    getChartColorMode: () => string | null | undefined;
    getChartStaticColor: () => string | null | undefined;
}

export interface DynamicPrimaryColorHost {
    chartOptions: ChartOptions;
}

export interface ScaleBoundsHost {
    yAxisMinRange: number;
}
