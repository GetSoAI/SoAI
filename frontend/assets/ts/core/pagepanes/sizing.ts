/* SoAI - Minimum-bounded pane width allocation [frontend/assets/ts/core/pagepanes/sizing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampNumber } from '@core/primitives/clampNumber.ts';

const PAGE_PANE_MINIMUM_WIDTH = 400;
const PAGE_PANE_MINIMUM_VIEWPORT_WIDTH = 1200;

const allocatePaneWidths = (available: number, proportions: readonly number[], minimum = PAGE_PANE_MINIMUM_WIDTH): number[] | null => {
    if (!Number.isFinite(available) || !Number.isFinite(minimum) || minimum <= 0 || proportions.length < 1 || proportions.length > 3 || proportions.some((value) => !Number.isFinite(value) || value <= 0)) return null;
    if (proportions.length === 1) return available > 0 ? [available] : null;
    if (available < proportions.length * minimum) return null;
    const largestProportion = Math.max(...proportions);
    const weights = proportions.map((value) => value / largestProportion);
    const widths = proportions.map(() => 0);
    const pending = new Set(proportions.keys());
    let remaining = available;
    while (pending.size > 0) {
        const total = [...pending].reduce((sum, index) => sum + (weights[index] ?? 0), 0);
        const constrained = [...pending].filter((index) => remaining * ((weights[index] ?? 0) / total) < minimum);
        if (constrained.length === 0) {
            for (const index of pending) widths[index] = remaining * ((weights[index] ?? 0) / total);
            break;
        }
        for (const index of constrained) {
            widths[index] = minimum;
            remaining -= minimum;
            pending.delete(index);
        }
    }
    const residual = available - widths.reduce((sum, width) => sum + width, 0);
    const largest = widths.indexOf(Math.max(...widths));
    widths[largest] = (widths[largest] ?? 0) + residual;
    return widths;
};

const resizePanePair = (widths: readonly number[], index: number, delta: number, minimum = PAGE_PANE_MINIMUM_WIDTH): number[] | null => {
    const first = widths[index];
    const second = widths[index + 1];
    if (!Number.isInteger(index) || index < 0 || first === undefined || second === undefined || !Number.isFinite(delta) || !Number.isFinite(minimum) || minimum <= 0 || widths.some((width) => !Number.isFinite(width) || width < minimum)) return null;
    const result = [...widths];
    const combined = first + second;
    if (!Number.isFinite(combined)) return null;
    result[index] = clampNumber(first + delta, minimum, combined - minimum);
    result[index + 1] = combined - result[index];
    return result;
};

export { PAGE_PANE_MINIMUM_WIDTH, PAGE_PANE_MINIMUM_VIEWPORT_WIDTH, allocatePaneWidths, resizePanePair };
