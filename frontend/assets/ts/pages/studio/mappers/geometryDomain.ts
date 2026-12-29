/* SoAI - Studio size choices and aspect captions [frontend/assets/ts/pages/studio/mappers/geometryDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioReferenceConstraint } from '@core/api/contracts/studioContextContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import type { StudioReachConstraint, StudioSizeSpec } from '@pages/studio/contracts/catalogDomain.ts';
import { fitsSize, greatestCommonDivisor, leastCommonMultiple } from '@pages/studio/mappers/catalogDomain.ts';

interface StudioSizeChoice {
    key: string;
    label: string;
    width: number;
    height: number;
}

const COMMON_RATIOS: readonly (readonly [number, number])[] = [
    [1, 1],
    [4, 3],
    [3, 4],
    [3, 2],
    [2, 3],
    [16, 9],
    [9, 16],
    [21, 9],
    [9, 21],
    [5, 4],
    [4, 5]
];
const RATIO_TOLERANCE = 0.03;
const REDUCED_RATIO_LIMIT = 32;
const PRESET_TARGET_PIXELS = 1024 * 1024;

const aspectRatio = (width: number, height: number): string => {
    if (width <= 0 || height <= 0) return '';
    const value = width / height;
    const nearest = COMMON_RATIOS.reduce((best, entry) => (Math.abs(entry[0] / entry[1] - value) < Math.abs(best[0] / best[1] - value) ? entry : best));
    if (Math.abs(nearest[0] / nearest[1] - value) / value <= RATIO_TOLERANCE) return `${String(nearest[0])}:${String(nearest[1])}`;
    const divisor = greatestCommonDivisor(width, height);
    return width / divisor <= REDUCED_RATIO_LIMIT && height / divisor <= REDUCED_RATIO_LIMIT ? `${String(width / divisor)}:${String(height / divisor)}` : `${value.toFixed(2)}:1`;
};

const shapeLabel = (width: number, height: number): string => {
    if (width === height) return i18n.t('studio.size.square');
    if (width * 9 >= height * 16) return i18n.t('studio.size.wide');
    return width > height ? i18n.t('studio.size.landscape') : i18n.t('studio.size.portrait');
};

const sizeKey = (width: number, height: number): string => `${String(width)}x${String(height)}`;

const PRESETS: readonly { label: () => string; ratio: readonly [number, number] }[] = [
    { label: () => i18n.t('studio.size.square'), ratio: [1, 1] },
    { label: () => i18n.t('studio.size.portrait'), ratio: [3, 4] },
    { label: () => i18n.t('studio.size.landscape'), ratio: [4, 3] },
    { label: () => i18n.t('studio.size.wide'), ratio: [16, 9] }
];

const align = (value: number, step: number): number => Math.round(value / step) * step;

const gridPreset = (size: Extract<StudioSizeSpec, { type: 'grid' }>, ratio: readonly [number, number]): { width: number; height: number } => {
    const [ratioWidth, ratioHeight] = ratio;
    const target = Math.min(size.maximumPixels, PRESET_TARGET_PIXELS);
    let width = align(Math.sqrt((target * ratioWidth) / ratioHeight), size.alignment.width);
    let height = align((width * ratioHeight) / ratioWidth, size.alignment.height);
    const withinBounds = (value: number): boolean => {
        const alignedHeight = align((value * ratioHeight) / ratioWidth, size.alignment.height);
        return value * alignedHeight <= size.maximumPixels && value <= size.maximum.width && alignedHeight <= size.maximum.height;
    };
    if (width > size.alignment.width && !withinBounds(width)) {
        let lower = 1;
        let upper = Math.floor(width / size.alignment.width);
        while (lower < upper) {
            const cell = Math.ceil((lower + upper) / 2);
            if (withinBounds(cell * size.alignment.width)) lower = cell;
            else upper = cell - 1;
        }
        width = lower * size.alignment.width;
        height = align((width * ratioHeight) / ratioWidth, size.alignment.height);
    }
    return { width: Math.max(size.minimum.width, width), height: Math.max(size.minimum.height, height) };
};

const sizeChoices = (size: StudioSizeSpec | null): StudioSizeChoice[] => {
    if (size === null) return [];
    if (size.type === 'fixed') return size.sizes.map((entry) => ({ key: sizeKey(entry.width, entry.height), label: shapeLabel(entry.width, entry.height), width: entry.width, height: entry.height }));
    const seen = new Set<string>();
    const choices: StudioSizeChoice[] = [];
    for (const preset of PRESETS) {
        const { width, height } = gridPreset(size, preset.ratio);
        const key = sizeKey(width, height);
        if (seen.has(key)) continue;
        seen.add(key);
        choices.push({ key, label: preset.label(), width, height });
    }
    return choices;
};

const MEGAPIXEL = 1_000_000;

const formatMegapixels = (pixels: number, options?: Intl.NumberFormatOptions): string => (options === undefined ? (pixels / MEGAPIXEL).toFixed(2) : i18n.formatNumber(pixels / MEGAPIXEL, options));

const formatDimensions = (width: number, height: number): string => `${i18n.formatNumber(width, { useGrouping: false })} × ${i18n.formatNumber(height, { useGrouping: false })}`;

interface StudioDimensions {
    readonly width: number;
    readonly height: number;
}

const validDimensions = (size: StudioDimensions | null): size is StudioDimensions => size !== null && Number.isSafeInteger(size.width) && Number.isSafeInteger(size.height) && size.width > 0 && size.height > 0;

const proportionalGridCandidate = (size: Extract<StudioSizeSpec, { type: 'grid' }>, reference: StudioDimensions, minimum: StudioDimensions, fittedWidth: number): StudioDimensions | null => {
    const divisor = greatestCommonDivisor(reference.width, reference.height);
    const width = reference.width / divisor;
    const height = reference.height / divisor;
    const step = leastCommonMultiple(size.alignment.width / greatestCommonDivisor(width, size.alignment.width), size.alignment.height / greatestCommonDivisor(height, size.alignment.height));
    const widthStep = width * step;
    const heightStep = height * step;
    const first = Math.ceil(Math.max(minimum.width / widthStep, minimum.height / heightStep));
    const last = Math.floor(Math.min(size.maximum.width / widthStep, size.maximum.height / heightStep, Math.sqrt(size.maximumPixels / widthStep / heightStep)));
    if (first > last || last < 1) return null;
    const scale = Math.max(first, Math.min(last, Math.round(fittedWidth / widthStep)));
    return { width: widthStep * scale, height: heightStep * scale };
};

const automaticEditSize = (size: StudioSizeSpec, maximumPixels: number, configured: StudioDimensions | null, reference: StudioDimensions | null): StudioSizeChoice | null => {
    const grid = size.type === 'grid' ? { ...size, maximumPixels: Math.min(size.maximumPixels, maximumPixels) } : null;
    const usable = (candidate: StudioDimensions): boolean => validDimensions(candidate) && fitsSize(candidate.width, candidate.height, grid ?? size) && pixels(candidate) <= maximumPixels;
    const presets = sizeChoices(grid ?? size).filter(usable);
    const minimum = grid === null ? null : { width: Math.ceil(grid.minimum.width / grid.alignment.width) * grid.alignment.width, height: Math.ceil(grid.minimum.height / grid.alignment.height) * grid.alignment.height };
    const anchor = configured !== null && usable(configured) ? configured : (presets[0] ?? minimum);
    if (anchor === null) return null;
    if (reference === null && configured !== null && usable(configured)) return { ...configured, key: sizeKey(configured.width, configured.height), label: shapeLabel(configured.width, configured.height) };
    const candidates: StudioDimensions[] = grid === null ? presets : [anchor];
    const basis = reference ?? (validDimensions(configured) ? configured : anchor);
    const targetPixels = grid === null ? pixels(basis) : Math.min(grid.maximumPixels, validDimensions(configured) ? pixels(configured) : pixels(anchor));
    let fittedWidth = Math.sqrt(targetPixels * (basis.width / basis.height));
    let fittedHeight = fittedWidth * (basis.height / basis.width);
    if (grid !== null && minimum !== null) {
        const scale = Math.min(1, grid.maximum.width / fittedWidth, grid.maximum.height / fittedHeight);
        fittedWidth *= scale;
        fittedHeight *= scale;
        const cells = (value: number, low: number, high: number, step: number): number[] => [Math.floor(value / step), Math.ceil(value / step)].map((cell) => Math.max(low, Math.min(Math.floor(high / step) * step, cell * step)));
        for (const width of cells(fittedWidth, minimum.width, grid.maximum.width, grid.alignment.width)) {
            for (const height of cells(fittedHeight, minimum.height, grid.maximum.height, grid.alignment.height)) candidates.push({ width, height });
        }
        const proportional = proportionalGridCandidate(grid, basis, minimum, fittedWidth);
        if (proportional !== null) candidates.push(proportional);
        candidates.push(minimum);
    }
    const error = (candidate: StudioDimensions): number => Math.abs(candidate.width / candidate.height / (basis.width / basis.height) - 1);
    const distance = (candidate: StudioDimensions): number => Math.hypot(candidate.width - fittedWidth, candidate.height - fittedHeight);
    const resolved = candidates.filter(usable).sort((left, right) => error(left) - error(right) || distance(left) - distance(right) || left.width - right.width || left.height - right.height)[0];
    if (resolved === undefined) return null;
    return presets.find((preset) => sameSize(preset, resolved)) ?? { ...resolved, key: sizeKey(resolved.width, resolved.height), label: shapeLabel(resolved.width, resolved.height) };
};

const BUILT_IN_UPSCALE_FACTOR = 4;
const PERMILLE = 1000;

const sameSize = (left: StudioDimensions, right: StudioDimensions): boolean => left.width === right.width && left.height === right.height;
const containsSize = (bound: StudioDimensions, size: StudioDimensions): boolean => size.width <= bound.width && size.height <= bound.height;
const pixels = (size: StudioDimensions): number => size.width * size.height;
const scaledSide = (value: number, numerator: number, denominator: number): number => Math.floor((2 * value * numerator + denominator) / (2 * denominator));

const aspectLockedSize = (reference: StudioDimensions, side: { width: number } | { height: number }): StudioDimensions => ('width' in side ? { width: side.width, height: Math.max(1, scaledSide(side.width, reference.height, reference.width)) } : { width: Math.max(1, scaledSide(side.height, reference.width, reference.height)), height: side.height });

const roundsTo = (reference: StudioDimensions, candidate: StudioDimensions, minimumSide = 0): boolean => candidate.height === Math.max(minimumSide, scaledSide(candidate.width, reference.height, reference.width)) || candidate.width === Math.max(minimumSide, scaledSide(candidate.height, reference.width, reference.height));

const followUpIntermediate = (execution: StudioDimensions, target: StudioDimensions): StudioDimensions => (isAspectLocked(execution, target) ? execution : maximumAspectLocked(target, execution));

const isAspectLocked = (reference: StudioDimensions, candidate: StudioDimensions): boolean => roundsTo(reference, candidate, 1) || roundsTo(candidate, reference, 1);

const maximumAspectLocked = (reference: StudioDimensions, bound: StudioDimensions): StudioDimensions => {
    const byWidth = aspectLockedSize(reference, { width: bound.width });
    return byWidth.height <= bound.height ? byWidth : aspectLockedSize(reference, { height: bound.height });
};

const projectedContentSide = (content: number, canvas: number, execution: number): number => {
    const start = Math.floor((canvas - content) / 2);
    return Math.max(1, Math.floor(((start + content) * execution) / canvas) - Math.ceil((start * execution) / canvas));
};

const editCanvasContent = (native: StudioDimensions, target: StudioDimensions, references: StudioReferenceConstraint, count: number, corePixels: number): StudioDimensions | null => {
    const { alignment, maximumAspectRatio } = references.preparation;
    const available = Math.min(references.maximumPixels, Math.floor(Math.min(references.maximumTotalPixels, corePixels) / count));
    if (maximumAspectRatio !== undefined && Math.max(native.width, native.height) > maximumAspectRatio * Math.min(native.width, native.height)) return null;
    let canvas = native;
    if (native.width % alignment !== 0 || native.height % alignment !== 0 || pixels(native) > available) {
        const divisor = greatestCommonDivisor(native.width, native.height);
        const width = native.width / divisor;
        const height = native.height / divisor;
        const scale = Math.min(divisor, Math.floor(Math.sqrt(Math.floor(available / (width * height)))));
        const aligned = scale - (scale % alignment);
        if (aligned === 0) return null;
        canvas = { width: width * aligned, height: height * aligned };
    }
    const content = maximumAspectLocked(target, canvas);
    return {
        width: projectedContentSide(content.width, canvas.width, native.width),
        height: projectedContentSide(content.height, canvas.height, native.height)
    };
};

const builtInUpscaleBound = (execution: StudioDimensions): StudioDimensions => ({ width: execution.width * BUILT_IN_UPSCALE_FACTOR, height: execution.height * BUILT_IN_UPSCALE_FACTOR });

const sourceBound = (reach: StudioReachConstraint): { side: StudioDimensions; pixels: number } => {
    const factor = Math.min(...reach.factors);
    const side = reach.size.type === 'grid' ? reach.size.maximum : { width: Math.max(...reach.size.sizes.map((size) => size.width)), height: Math.max(...reach.size.sizes.map((size) => size.height)) };
    const sizePixels = reach.size.type === 'grid' ? reach.size.maximumPixels : Math.max(...reach.size.sizes.map(pixels));
    return { side: { width: Math.floor(side.width / factor), height: Math.floor(side.height / factor) }, pixels: Math.min(reach.sourcePixels, Math.floor(Math.min(sizePixels, reach.outputPixels) / (factor * factor))) };
};

const fitsAspectTolerance = (source: StudioDimensions, fitted: StudioDimensions, tolerance: number): boolean => {
    const sourceRatio = source.width * fitted.height;
    return Math.abs(sourceRatio - fitted.width * source.height) * PERMILLE <= tolerance * sourceRatio;
};

const fitsSourceGeometry = (source: StudioDimensions, target: StudioDimensions, { maximumAspectRatio, aspectTolerancePermille }: StudioReachConstraint['preparation'], alignment: number): boolean => Math.min(target.width, target.height) >= alignment && target.width % alignment === 0 && target.height % alignment === 0 && (maximumAspectRatio === undefined || Math.max(target.width, target.height) <= maximumAspectRatio * Math.min(target.width, target.height)) && fitsAspectTolerance(source, target, aspectTolerancePermille);

const fitAlignedReference = (source: StudioDimensions, bound: { side: StudioDimensions; pixels: number }, preparation: StudioReachConstraint['preparation']): StudioDimensions | null => {
    const { alignment, aspectTolerancePermille: tolerance, maximumAspectRatio } = preparation;
    const maximum = { width: Math.min(bound.side.width, source.width), height: Math.min(bound.side.height, source.height) };
    const shortCap = Math.floor(Math.sqrt(bound.pixels));
    let best: StudioDimensions | null = null;
    let bestError = Infinity;
    for (const widthIsFixed of [true, false]) {
        const fixedBound = widthIsFixed ? maximum.width : maximum.height;
        const otherBound = widthIsFixed ? maximum.height : maximum.width;
        for (let fixed = alignment; fixed <= Math.min(fixedBound, shortCap); fixed += alignment) {
            let other = Math.min(otherBound, Math.floor(bound.pixels / fixed), maximumAspectRatio === undefined ? Infinity : maximumAspectRatio * fixed);
            if (!widthIsFixed) other = Math.min(other, Math.floor(((PERMILLE + tolerance) * source.width * fixed) / (PERMILLE * source.height)));
            else if (tolerance < PERMILLE) other = Math.min(other, Math.floor((PERMILLE * fixed * source.height) / ((PERMILLE - tolerance) * source.width)));
            other -= other % alignment;
            if (other < alignment) continue;
            const candidate = widthIsFixed ? { width: fixed, height: other } : { width: other, height: fixed };
            if (!fitsSourceGeometry(source, candidate, preparation, alignment)) continue;
            const reference = source.width * candidate.height;
            const error = Math.abs(reference - candidate.width * source.height) / reference;
            if (best === null || pixels(candidate) > pixels(best) || (pixels(candidate) === pixels(best) && (error < bestError || (error === bestError && candidate.width < best.width)))) {
                best = candidate;
                bestError = error;
            }
        }
    }
    return best;
};

const fitReference = (source: StudioDimensions, preparation: StudioReachConstraint['preparation'], bound: { side: StudioDimensions; pixels: number }, allowUpscalePadding = false): StudioDimensions | null => {
    const sourcePixels = pixels(source);
    if (sourcePixels > preparation.maximumSourcePixels) return null;
    const { alignment } = preparation;
    if (sourcePixels <= bound.pixels && containsSize(bound.side, source) && fitsSourceGeometry(source, source, preparation, alignment)) return source;
    if (preparation.policy === 'preserve') return null;
    let { width, height } = source;
    if (sourcePixels > bound.pixels) {
        width = Math.min(source.width, Math.floor(Math.sqrt(Math.floor((bound.pixels * source.width) / source.height))));
        height = Math.min(source.height, Math.floor((width * source.height) / source.width));
        while (width * height > bound.pixels) {
            width -= 1;
            height = Math.floor((width * source.height) / source.width);
        }
    }
    if (width > bound.side.width) [width, height] = [bound.side.width, Math.floor((bound.side.width * source.height) / source.width)];
    if (height > bound.side.height) [width, height] = [Math.floor((bound.side.height * source.width) / source.height), bound.side.height];
    if (allowUpscalePadding && Math.min(width, height) < alignment) {
        const landscape = source.width >= source.height;
        const [longBound, shortBound] = landscape ? [bound.side.width, bound.side.height] : [bound.side.height, bound.side.width];
        const longCap = Math.floor(Math.min(longBound, Math.floor(bound.pixels / alignment)) / alignment) * alignment;
        if (Math.min(longCap, shortBound) < alignment) return null;
        const [sourceLong, sourceShort] = landscape ? [source.width, source.height] : [source.height, source.width];
        const longSide = Math.min(sourceLong, longCap);
        const shortSide = Math.max(1, Math.floor((longSide * sourceShort) / sourceLong));
        if (shortSide >= alignment) return null;
        const fitted = landscape ? { width: longSide, height: shortSide } : { width: shortSide, height: longSide };
        return fitsSourceGeometry(source, fitted, preparation, 1) ? fitted : null;
    }
    width -= width % alignment;
    height -= height % alignment;
    const fitted = { width, height };
    return fitsSourceGeometry(source, fitted, preparation, alignment) ? fitted : fitAlignedReference(source, bound, preparation);
};

const fitSource = (source: StudioDimensions, reach: StudioReachConstraint): StudioDimensions | null => fitReference(source, reach.preparation, sourceBound(reach), reach.allowUpscalePadding);

const upscaleExecutions = (fitted: StudioDimensions, reach: StudioReachConstraint): StudioDimensions[] => {
    const { alignment } = reach.preparation;
    const pad = reach.allowUpscalePadding && Math.min(fitted.width, fitted.height) < alignment;
    const canvas = pad ? { width: Math.ceil(fitted.width / alignment) * alignment, height: Math.ceil(fitted.height / alignment) * alignment } : fitted;
    return [...reach.factors]
        .sort((left, right) => left - right)
        .filter((factor) => {
            const execution = { width: canvas.width * factor, height: canvas.height * factor };
            return pixels(execution) <= reach.executionPixels && fitsSize(execution.width, execution.height, reach.size);
        })
        .map((factor) => ({ width: fitted.width * factor, height: fitted.height * factor }));
};

const memberReach = (source: StudioDimensions, reach: StudioReachConstraint): StudioDimensions | null => {
    const fitted = fitSource(source, reach);
    if (fitted === null) return null;
    return upscaleExecutions(fitted, reach).reduce<StudioDimensions | null>((best, execution) => {
        const delivery = maximumAspectLocked(source, builtInUpscaleBound(execution));
        return best === null || pixels(delivery) > pixels(best) ? delivery : best;
    }, null);
};

const upscaleReach = (source: StudioDimensions, members: readonly StudioReachConstraint[]): StudioDimensions | null =>
    members.reduce<StudioDimensions | null | undefined>((common, reach) => {
        if (common === null) return null;
        const maximum = memberReach(source, reach);
        return maximum === null ? null : common === undefined || pixels(maximum) < pixels(common) ? maximum : common;
    }, undefined) ?? null;

const canUpscaleTo = (source: StudioDimensions, delivery: StudioDimensions, members: readonly StudioReachConstraint[]): boolean =>
    members.length > 0 &&
    isAspectLocked(source, delivery) &&
    members.every((reach) => {
        const fitted = fitSource(source, reach);
        return fitted !== null && upscaleExecutions(fitted, reach).some((execution) => containsSize(builtInUpscaleBound(execution), delivery));
    });

export { automaticEditSize, aspectLockedSize, aspectRatio, builtInUpscaleBound, canUpscaleTo, containsSize, editCanvasContent, fitReference, fitSource, followUpIntermediate, formatDimensions, formatMegapixels, isAspectLocked, maximumAspectLocked, roundsTo, sameSize, sizeChoices, sizeKey, upscaleReach, validDimensions };
export type { StudioDimensions, StudioSizeChoice };
