/* SoAI - Shared charts constants [frontend/assets/ts/core/charts/constants.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

interface ChartPadding {
    top: number;
    right: number;
    bottom: number;
    left: number;
}

const DEFAULT_CHART_PADDING: Readonly<ChartPadding> = Object.freeze({
    top: 45,
    right: 116,
    bottom: 20,
    left: 30
});

const DEFAULT_CHART_TYPE_SEQUENCE: readonly string[] = Object.freeze(['precision-line', 'area', 'deviation', 'bar', 'candlestick', 'heikin-ashi']);

const CHART_FULL_VALUE_LIMIT = 100_000;

const HISTORY_CHART_MIN_HEIGHT = 40;

const DEFAULT_PRIMARY_BOTTOM_AXIS_PADDING = 14;

const INTERACTION_CLASS_MAP: Readonly<Record<string, string>> = Object.freeze({
    pan: 'is-pan-active',
    yAxis: 'is-y-resize-active',
    xAxis: 'is-x-resize-active'
});

const DOUBLE_TAP_CONFIG = Object.freeze({
    timeThreshold: 300,
    distanceThreshold: 25
});

export { CHART_FULL_VALUE_LIMIT, DEFAULT_CHART_PADDING, DEFAULT_CHART_TYPE_SEQUENCE, DEFAULT_PRIMARY_BOTTOM_AXIS_PADDING, DOUBLE_TAP_CONFIG, HISTORY_CHART_MIN_HEIGHT, INTERACTION_CLASS_MAP };
export type { ChartPadding };
