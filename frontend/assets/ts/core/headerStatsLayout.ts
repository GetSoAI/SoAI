/* SoAI - Shared frontend header stats layout [frontend/assets/ts/core/headerStatsLayout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureElementBorderBoxDimensions, measureLayoutBox, measureUiViewport } from '@core/layout/elementGeometry.ts';
import { applyCheckerboardClasses, resolveCheckerboardClass } from '@core/dom/checkerboardAssignment.ts';
import { dom, optionalHTMLElement } from '@core/dom/dom.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { syncAttributeValue, syncStyleProperty } from '@core/dom/patching.ts';
import { applyAdaptiveNumbers } from '@core/ui/adaptiveNumber.ts';

const DEFAULT_MIN_WIDTH = 160;
const ADAPTIVE_STAT_VALUE_SELECTOR = '[data-full-value][data-compact-value]';

const toNumber = (value: string | undefined): number | null => {
    const count = Number.parseFloat(String(value));
    return Number.isFinite(count) ? count : null;
};

const resolveMinWidth = (container: HTMLElement, sample: HTMLElement | null): number => {
    const containerStyle = getComputedStyleStrict(container);
    const varWidth = toNumber(containerStyle?.getPropertyValue('--ui-page-header-stats-min-width'));
    const sampleStyle = sample ? getComputedStyleStrict(sample) : null;
    const cardWidth = toNumber(sampleStyle?.minWidth);
    return (cardWidth && cardWidth > 0 ? cardWidth : null) ?? (varWidth && varWidth > 0 ? varWidth : null) ?? DEFAULT_MIN_WIDTH;
};

const resolveGap = (container: HTMLElement): number => {
    const style = getComputedStyleStrict(container);
    const gap = toNumber(style?.columnGap) ?? toNumber(style?.gap) ?? 0;
    return gap > 0 ? gap : 0;
};

const measureSummaryCardWidths = (container: HTMLElement, cards: HTMLElement[]): number[] => {
    const maxWidths = cards.map((card) => ({ value: card.style.getPropertyValue('max-width'), priority: card.style.getPropertyPriority('max-width') }));
    try {
        cards.forEach((card) => card.style.setProperty('max-width', 'none', 'important'));
        applyAdaptiveNumbers(container, ADAPTIVE_STAT_VALUE_SELECTOR);
        return cards.map((card) => measureElementBorderBoxDimensions(card).width);
    } finally {
        cards.forEach((card, index) => {
            const maxWidth = maxWidths[index];
            if (!maxWidth || !maxWidth.value) card.style.removeProperty('max-width');
            else card.style.setProperty('max-width', maxWidth.value, maxWidth.priority);
        });
    }
};

interface CalculateVisibleStatsParameters {
    availableWidth: number;
    minWidth: number;
    gap: number;
    totalCards: number;
}

const calculateVisibleStats = ({ availableWidth, minWidth, gap, totalCards }: CalculateVisibleStatsParameters): number => {
    const width = Number.isFinite(availableWidth) && availableWidth > 0 ? availableWidth : 0;
    const min = Number.isFinite(minWidth) && minWidth > 0 ? minWidth : DEFAULT_MIN_WIDTH;
    const safeGap = Number.isFinite(gap) && gap >= 0 ? gap : 0;
    const count = Number.isFinite(totalCards) && totalCards > 0 ? Math.floor(totalCards) : 0;
    if (!count) return 0;
    const capacity = Math.floor((width + safeGap) / (min + safeGap));
    const visible = clampNumber(capacity || 1, 1, count);
    return visible;
};

const applyHeaderStatsLayout = (container: HTMLElement | null): number => {
    if (!container) return 0;
    const candidates = dom.resolveAll('.ui-page-header-stats__card:not(.ui-page-header-stats__card--suppressed)', container).map((card) => {
        if (!(card instanceof HTMLElement)) throw new TypeError('Header stat card must be an HTML element');
        return card;
    });
    const cards = candidates.filter((card) => {
        const minimum = card.dataset['statMinViewportWidth'];
        if (!minimum || measureUiViewport(container).width >= Number(minimum)) return true;
        if (!card.classList.contains('ui-page-header-stats__card--hidden')) card.classList.add('ui-page-header-stats__card--hidden');
        syncAttributeValue(card, 'aria-hidden', 'true');
        return false;
    });
    if (!cards.length) return 0;
    if (!container.classList.contains('ui-page-header-stats--compact')) container.classList.add('ui-page-header-stats--compact');
    if (container.dataset['statsSummary'] === 'true') {
        const summary = container.closest('.page-header-stats-summary');
        summary?.classList.remove('page-header-stats-summary--chevron');
        const availableWidth = container.clientWidth;
        if (availableWidth <= 0 && !summary?.getClientRects().length) return cards.filter((card) => !card.classList.contains('ui-page-header-stats__card--hidden')).length;
        const chevron = optionalHTMLElement(dom.resolve(':scope > .page-header-stats-chevron', container), 'Header statistics chevron');
        for (const card of cards) {
            if (card.classList.contains('ui-page-header-stats__card--hidden')) card.classList.remove('ui-page-header-stats__card--hidden');
        }
        const gap = resolveGap(container);
        const chevronWidth = chevron ? measureElementBorderBoxDimensions(chevron).width : 0;
        const contentWidth = availableWidth - (chevron ? chevronWidth + gap : 0);
        const widths = measureSummaryCardWidths(container, cards);
        let usedWidth = 0;
        let visible = 0;
        for (const width of widths) {
            const nextWidth = usedWidth + (visible > 0 ? gap : 0) + width;
            if (width <= 0 || nextWidth > contentWidth) break;
            usedWidth = nextWidth;
            visible += 1;
        }
        cards.forEach((card, index) => {
            const hidden = index >= visible;
            card.classList.toggle('ui-page-header-stats__card--hidden', hidden);
            syncAttributeValue(card, 'aria-hidden', hidden ? 'true' : 'false');
        });
        summary?.classList.toggle('page-header-stats-summary--chevron', visible === 0);
        return visible;
    }
    const minWidth = resolveMinWidth(container, cards[0] ?? null);
    const gap = resolveGap(container);
    const availableWidth = container.clientWidth || measureLayoutBox(container).width || 0;
    if (availableWidth <= 0) {
        return cards.filter((card) => !card.classList.contains('ui-page-header-stats__card--hidden')).length;
    }

    const visible = calculateVisibleStats({
        availableWidth,
        minWidth,
        gap,
        totalCards: cards.length
    });
    syncStyleProperty(container, '--header-stats-columns', `${visible}`);
    cards.forEach((card, index) => {
        const hidden = index >= visible;
        card.classList.toggle('ui-page-header-stats__card--hidden', hidden);
        syncAttributeValue(card, 'aria-hidden', hidden ? 'true' : 'false');
    });
    const visibleCards = cards.slice(0, visible);
    applyCheckerboardClasses(
        visibleCards,
        visibleCards.map((_card, index) => resolveCheckerboardClass(index))
    );
    for (const element of dom.resolveAll(ADAPTIVE_STAT_VALUE_SELECTOR, container)) {
        if (!(element instanceof HTMLElement)) throw new TypeError('Adaptive header stat value must be an HTML element');
    }
    applyAdaptiveNumbers(container, ADAPTIVE_STAT_VALUE_SELECTOR);
    return visible;
};

export { applyHeaderStatsLayout, calculateVisibleStats };

export type { CalculateVisibleStatsParameters };
