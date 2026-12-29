/* SoAI - Shared models chart markup [frontend/assets/ts/core/models/requestdistributionglass/chartMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { easeOutCubic, scaleChartAnimationDurationMs, SERIES_TRANSITION_MS } from '@core/animations/chartMotion.ts';
import { reconcileElementChildrenFromTrustedHtml } from '@core/dom/childNodeReconciliation.ts';
import { getCancelAnimationFrame, getRequestAnimationFrame, requirePerformanceNow } from '@core/environment/public.ts';
import { buildRequestDistributionDatasetFromEntries, type RequestDistributionEntry } from '@core/models/requestDistribution.ts';
import { EMPTY_REQUEST_DISTRIBUTION_SIGNATURE, claimRequestDistributionRender, computeRequestDistributionChartSignature } from '@core/models/requestDistributionRenderState.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { buildBarsGlassParts } from '@core/models/requestdistributionglass/bars.ts';
import { buildCoinstackGlassParts } from '@core/models/requestdistributionglass/coinstack.ts';
import { vectorOverlayMarkup } from '@core/models/requestdistributionglass/glassMaterial.ts';
import type { RequestDistributionGlassInput, RequestDistributionGlassParts } from '@core/models/requestdistributionglass/glassParts.ts';
import { buildPieGlassParts } from '@core/models/requestdistributionglass/pie.ts';
import { buildSpheresGlassParts } from '@core/models/requestdistributionglass/spheres.ts';
import type { RequestDistributionChartKind } from '@core/models/requestDistributionKind.ts';
import { formatVectorNumber } from '@core/ui/icons/requestDistributionVectorMarkup.ts';

interface RenderRequestDistributionChartOptions extends RequestDistributionGlassInput {
    kind: RequestDistributionChartKind;
    animateValueChanges: boolean;
}

interface RequestDistributionChartMotion {
    layout: string;
    shownEntries: readonly RequestDistributionEntry[];
    frameHandle: number;
}

interface RequestDistributionEntryShare {
    ofTotal: number;
    ofMax: number;
}

const STAGE_CLASS = 'distribution-chart-3d__stage';
const EMPTY_CLASS = 'distribution-chart-3d__empty';
const MIN_ANIMATED_SHARE_CHANGE = 0.004;
const ABSENT_ENTRY_SHARE: RequestDistributionEntryShare = { ofTotal: 0, ofMax: 0 };

const chartMotions = new WeakMap<HTMLElement, RequestDistributionChartMotion>();

const buildGlassParts = (options: RenderRequestDistributionChartOptions): RequestDistributionGlassParts => {
    const input: RequestDistributionGlassInput = { width: options.width, height: options.height, dataset: options.dataset, colors: options.colors };
    if (options.kind === 'bars3d') {
        return buildBarsGlassParts(input);
    }
    if (options.kind === 'spheres3d') {
        return buildSpheresGlassParts(input);
    }
    if (options.kind === 'coinstack3d') {
        return buildCoinstackGlassParts(input);
    }
    return buildPieGlassParts(input);
};

const renderRequestDistributionChartMarkup = (options: RenderRequestDistributionChartOptions): TrustedHtml => {
    const parts = buildGlassParts(options);
    const overlay = vectorOverlayMarkup(options.width, options.height, parts.defs, parts.rims);
    const width = formatVectorNumber(options.width);
    const height = formatVectorNumber(options.height);
    return uiHtml`<div class="${STAGE_CLASS}" style="inset:auto;left:50%;top:50%;width:${width}px;height:${height}px;transform:translate(-50%, -50%)">${parts.bodies}${overlay}</div>`;
};

const describeChartLayout = (options: RenderRequestDistributionChartOptions): string => `${options.kind}|${String(options.width)}|${String(options.height)}|${options.colors.join(',')}`;

const mapEntryShares = (entries: readonly RequestDistributionEntry[]): Map<string, RequestDistributionEntryShare> => {
    const total = entries.reduce((sum, entry) => sum + entry.value, 0);
    const max = entries.reduce((highest, entry) => Math.max(highest, entry.value), 0);
    return new Map(entries.map((entry) => [entry.key, { ofTotal: total > 0 ? entry.value / total : 0, ofMax: max > 0 ? entry.value / max : 0 }]));
};

const measureShareChange = (fromEntries: readonly RequestDistributionEntry[], toEntries: readonly RequestDistributionEntry[]): number => {
    const fromShares = mapEntryShares(fromEntries);
    const toShares = mapEntryShares(toEntries);
    let change = 0;
    for (const key of new Set([...fromShares.keys(), ...toShares.keys()])) {
        const fromShare = fromShares.get(key) ?? ABSENT_ENTRY_SHARE;
        const toShare = toShares.get(key) ?? ABSENT_ENTRY_SHARE;
        change = Math.max(change, Math.abs(fromShare.ofTotal - toShare.ofTotal), Math.abs(fromShare.ofMax - toShare.ofMax));
    }
    return change;
};

const blendEntries = (fromEntries: readonly RequestDistributionEntry[], toEntries: readonly RequestDistributionEntry[], progress: number): RequestDistributionEntry[] => {
    const blend = (start: number, end: number): number => start + (end - start) * progress;
    const fromByKey = new Map(fromEntries.map((entry) => [entry.key, entry]));
    const targetKeys = new Set(toEntries.map((entry) => entry.key));
    const arriving = toEntries.map((entry) => {
        const previous = fromByKey.get(entry.key);
        return { ...entry, value: blend(previous?.value ?? 0, entry.value), ratio: blend(previous?.ratio ?? 0, entry.ratio) };
    });
    const leaving = fromEntries.filter((entry) => !targetKeys.has(entry.key)).map((entry) => ({ ...entry, value: blend(entry.value, 0), ratio: blend(entry.ratio, 0) }));
    return [...arriving, ...leaving];
};

const cancelChartMotion = (mount: HTMLElement): void => {
    const motion = chartMotions.get(mount);
    if (motion && motion.frameHandle !== 0) {
        getCancelAnimationFrame()(motion.frameHandle);
        motion.frameHandle = 0;
    }
};

const tweenChartValues = (mount: HTMLElement, options: RenderRequestDistributionChartOptions, motion: RequestDistributionChartMotion, finalMarkup: TrustedHtml, durationMs: number): void => {
    const fromEntries = motion.shownEntries;
    const toEntries = options.dataset.entries;
    const startTime = requirePerformanceNow()();
    const drawFrame = (timestamp: number): void => {
        const progress = easeOutCubic((timestamp - startTime) / durationMs);
        if (progress >= 1 || !mount.isConnected) {
            motion.shownEntries = toEntries;
            motion.frameHandle = 0;
            reconcileElementChildrenFromTrustedHtml({ target: mount, html: finalMarkup });
            return;
        }
        motion.shownEntries = blendEntries(fromEntries, toEntries, progress);
        reconcileElementChildrenFromTrustedHtml({ target: mount, html: renderRequestDistributionChartMarkup({ ...options, dataset: buildRequestDistributionDatasetFromEntries(motion.shownEntries) }) });
        motion.frameHandle = getRequestAnimationFrame()(drawFrame);
    };
    motion.frameHandle = getRequestAnimationFrame()(drawFrame);
};

const renderRequestDistributionChart = (mount: HTMLElement, options: RenderRequestDistributionChartOptions): void => {
    if (!claimRequestDistributionRender(mount, computeRequestDistributionChartSignature(options))) {
        return;
    }
    const finalMarkup = renderRequestDistributionChartMarkup(options);
    const layout = describeChartLayout(options);
    const previous = chartMotions.get(mount);
    cancelChartMotion(mount);
    const durationMs = options.animateValueChanges ? scaleChartAnimationDurationMs(SERIES_TRANSITION_MS, mount) : 0;
    if (!previous || previous.layout !== layout || durationMs === 0 || measureShareChange(previous.shownEntries, options.dataset.entries) < MIN_ANIMATED_SHARE_CHANGE) {
        chartMotions.set(mount, { layout, shownEntries: options.dataset.entries, frameHandle: 0 });
        reconcileElementChildrenFromTrustedHtml({ target: mount, html: finalMarkup });
        return;
    }
    tweenChartValues(mount, options, previous, finalMarkup, durationMs);
};

const renderRequestDistributionEmptyState = (mount: HTMLElement, text: string): void => {
    cancelChartMotion(mount);
    chartMotions.delete(mount);
    if (!claimRequestDistributionRender(mount, EMPTY_REQUEST_DISTRIBUTION_SIGNATURE)) {
        return;
    }
    reconcileElementChildrenFromTrustedHtml({ target: mount, html: uiHtml`<div class="${EMPTY_CLASS}">${text}</div>` });
};

export { renderRequestDistributionChart, renderRequestDistributionEmptyState };
export type { RenderRequestDistributionChartOptions };
