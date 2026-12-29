/* SoAI - Dashboard page throughput domain [frontend/assets/ts/pages/dashboard/controllers/dashboardThroughputDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { GaugeDialReading } from '@core/ui/icons/gaugedial/types.ts';
import { resolveGradientColor, type GradientColorStop } from '@core/ui/progressColors.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatInvariantNumber } from '@core/localization/public.ts';
import { isFiniteNumber } from '@core/typeGuards.ts';
import { resolveMetricsActiveInferences, resolveMetricsCurrentTokenRateOrNull, resolveMetricsTotalTokens, type Metrics } from '@features/metrics/public.ts';

interface ThroughputStat {
    key: string;
    getLabel: () => string;
    read: (metrics: Metrics) => number;
}

interface ThroughputSample {
    metrics: Metrics;
    requestsPerSecond: number | null;
}

interface ThroughputMetric {
    key: string;
    getUnit: () => string;
    getName: () => string;
    getSubtitle: () => string;
    halfScale: number;
    endPercent: number;
    floor: number;
    decimals: number;
    read: (sample: ThroughputSample) => number | null;
}

const THROUGHPUT_HALF_SATURATION_LEVEL = 120;
const THROUGHPUT_FULL_DIGITS_LIMIT = 100_000;
const THROUGHPUT_OVER_TONE = 'var(--dashboard-throughput-tone-gold)';
const THROUGHPUT_TONE_BANDS: readonly (GradientColorStop & { blendsIntoNext: boolean })[] = [
    { position: 0, token: '--dashboard-throughput-tone-idle', blendsIntoNext: true },
    { position: 10, token: '--dashboard-throughput-tone-faint-blue', blendsIntoNext: true },
    { position: 25, token: '--dashboard-throughput-tone-blue', blendsIntoNext: true },
    { position: 50, token: '--dashboard-throughput-tone-cyan', blendsIntoNext: true },
    { position: 75, token: '--dashboard-throughput-tone-green', blendsIntoNext: true },
    { position: 150, token: '--dashboard-throughput-tone-lime', blendsIntoNext: true },
    { position: 250, token: '--dashboard-throughput-tone-yellow', blendsIntoNext: false }
];
const THROUGHPUT_TONE_STOPS: readonly GradientColorStop[] = THROUGHPUT_TONE_BANDS.flatMap((band, index) => {
    const next = THROUGHPUT_TONE_BANDS[index + 1];
    const start = { position: band.position, token: band.token };
    if (!next) return [start];
    return [start, { position: band.blendsIntoNext ? (band.position + next.position) / 2 : next.position, token: band.token }];
});

const readCount = (value: number | undefined): number => (isFiniteNumber(value) ? value : 0);
const THROUGHPUT_STATS: readonly ThroughputStat[] = [
    { key: 'active', getLabel: () => i18n.t('dashboard.sections.throughput.active'), read: resolveMetricsActiveInferences },
    { key: 'queueDepth', getLabel: () => i18n.t('dashboard.sections.throughput.queueDepth'), read: (metrics) => readCount(metrics.director?.gauges?.queueSize) },
    { key: 'pendingLoads', getLabel: () => i18n.t('dashboard.sections.throughput.pendingLoads'), read: (metrics) => readCount(metrics.director?.gauges?.pendingLoads) },
    { key: 'totalRequests', getLabel: () => i18n.t('metrics.stats.totalRequests'), read: (metrics) => readCount(metrics.director?.requests?.completed) },
    { key: 'totalTokens', getLabel: () => i18n.t('metrics.stats.tokensGenerated'), read: resolveMetricsTotalTokens }
];

const THROUGHPUT_METRICS: readonly ThroughputMetric[] = [
    {
        key: 'rate',
        getUnit: () => i18n.t('dashboard.sections.throughput.unit'),
        getName: () => i18n.t('dashboard.sections.throughput.name'),
        getSubtitle: () => i18n.t('dashboard.sections.throughput.subtitle'),
        halfScale: THROUGHPUT_HALF_SATURATION_LEVEL,
        endPercent: 97.5,
        floor: 20,
        decimals: 0,
        read: ({ metrics }) => resolveMetricsCurrentTokenRateOrNull(metrics)
    },
    {
        key: 'requests',
        getUnit: () => i18n.t('dashboard.sections.throughput.metrics.requests.unit'),
        getName: () => i18n.t('dashboard.sections.throughput.metrics.requests.name'),
        getSubtitle: () => i18n.t('dashboard.sections.throughput.metrics.requests.subtitle'),
        halfScale: 0.5,
        endPercent: 95,
        floor: 1,
        decimals: 1,
        read: ({ requestsPerSecond }) => requestsPerSecond
    }
];

const formatThroughputValue = (value: number | null, fractionDigits: number): string => {
    if (value === null) return i18n.t('common.notAvailableShort');
    return value < THROUGHPUT_FULL_DIGITS_LIMIT ? formatInvariantNumber(value, { minimumFractionDigits: fractionDigits, maximumFractionDigits: fractionDigits }) : formatInvariantNumber(value, { notation: 'compact', maximumFractionDigits: 0 });
};
const formatThroughputWhole = (value: number | null): string => formatThroughputValue(value, 0);
const formatThroughputDecimal = (value: number | null): string => formatThroughputValue(value, 1);
const resolveThroughputFormatter = (metric: ThroughputMetric): ((value: number | null) => string) => (metric.decimals ? formatThroughputDecimal : formatThroughputWhole);

const resolveEndLevel = (metric: ThroughputMetric): number => (THROUGHPUT_HALF_SATURATION_LEVEL * metric.endPercent) / (100 - metric.endPercent);
const resolveLevelColor = (level: number): string => resolveGradientColor(THROUGHPUT_TONE_STOPS, level, 'oklch');

const resolveThroughputReading = (metric: ThroughputMetric, reading: number | null): GaugeDialReading => {
    const value = reading !== null && Number.isFinite(reading) ? Math.max(0, reading) : null;
    const level = ((value ?? 0) / metric.halfScale) * THROUGHPUT_HALF_SATURATION_LEVEL;
    const endLevel = resolveEndLevel(metric);
    const overflow = Math.max(0, (level - endLevel) / (2 * endLevel));
    return {
        percent: (level / (level + THROUGHPUT_HALF_SATURATION_LEVEL)) * 100,
        value,
        overflow,
        color: overflow > 0 ? THROUGHPUT_OVER_TONE : resolveLevelColor(level)
    };
};

export { THROUGHPUT_METRICS, THROUGHPUT_STATS, resolveThroughputFormatter, resolveThroughputReading };
export type { ThroughputMetric, ThroughputSample };
