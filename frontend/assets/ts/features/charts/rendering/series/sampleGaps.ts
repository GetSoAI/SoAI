/* SoAI - Chart sample gap classification [frontend/assets/ts/features/charts/rendering/series/sampleGaps.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const isMissingSampleInterval = (previousTimestamp: number, currentTimestamp: number, expectedIntervalMs: number): boolean => {
    return Number.isFinite(previousTimestamp) && Number.isFinite(currentTimestamp) && Number.isFinite(expectedIntervalMs) && expectedIntervalMs > 0 && currentTimestamp - previousTimestamp > expectedIntervalMs * 1.5;
};

type SampleGapType = 'continuous' | 'unknown' | 'offline';

const resolveSampleGapType = (previousTimestamp: number, currentTimestamp: number, intervalMs: number, offlineGapsMs: readonly number[][] | undefined): SampleGapType => {
    if (!isMissingSampleInterval(previousTimestamp, currentTimestamp, intervalMs)) return 'continuous';
    if (offlineGapsMs === undefined) return 'offline';
    return offlineGapsMs.some(([previous, current]) => previous === previousTimestamp && current === currentTimestamp) ? 'offline' : 'unknown';
};

export { isMissingSampleInterval, resolveSampleGapType };
export type { SampleGapType };
