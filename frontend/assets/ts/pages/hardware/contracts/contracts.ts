/* SoAI - Hardware page boundary contracts [frontend/assets/ts/pages/hardware/contracts/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { DisposableResource } from '@core/resourcetracker/types.ts';
import type { HistoryChartInstance, HistoryChartOhlcModule } from '@features/charts/public.ts';
type ChartInstance = HistoryChartInstance;
type ChartOhlcContract = HistoryChartOhlcModule;

type ResourcesInterface = {
    untrack?(handle: DisposableResource): void;
};

export type { ChartInstance, ChartOhlcContract, ResourcesInterface };
