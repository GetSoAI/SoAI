/* SoAI - Expanded header statistics count-up motion [frontend/assets/ts/core/routing/pages/basepagelayout/headerStatsCountUp.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { getCancelAnimationFrame, getPerformance, getRequestAnimationFrame } from '@core/environment/public.ts';
import { getNumberFormat, getResolvedLocalizationLocale } from '@core/localization/public.ts';

const running = new WeakMap<HTMLElement, () => void>();
const COUNT_UP_DURATION_MS = 1000;

interface ResolvedCounter {
    value: number;
    format(value: number): string;
}

interface CountUpValue {
    sourceText: string;
    fromValue: number;
    targetValue: number;
    startedAt: number;
    format: ((value: number) => string) | null;
}

const resolveCounter = (text: string): ResolvedCounter | null => {
    const suffix = /(?:%| [KMGTPE]?B)$/u.exec(text)?.[0] ?? '';
    const raw = text.slice(0, text.length - suffix.length);
    const invariant = Boolean(suffix) || /^-?\d+$/u.test(raw);
    const locale = invariant ? 'en-US' : getResolvedLocalizationLocale();
    let normalized = raw;
    if (!invariant) {
        const digits = getNumberFormat(locale, { useGrouping: false });
        for (let digit = 0; digit < 10; digit += 1) normalized = normalized.replaceAll(digits.format(digit), String(digit));
        for (const part of digits.formatToParts(-1.5)) {
            if (part.type === 'minusSign') normalized = normalized.replaceAll(part.value, '-');
            if (part.type === 'literal') normalized = normalized.replaceAll(part.value, '');
        }
        const parts = getNumberFormat(locale, {}).formatToParts(123456.7);
        for (const part of parts) {
            if (part.type === 'group') normalized = normalized.replaceAll(part.value, '');
            if (part.type === 'decimal') normalized = normalized.replaceAll(part.value, '.');
        }
    }
    if (!/^-?\d+(?:\.\d+)?$/u.test(normalized)) return null;
    const decimals = normalized.split('.')[1]?.length ?? 0;
    const units = Number(normalized.replace('.', ''));
    if (!Number.isSafeInteger(units) || decimals > 20) return null;
    const scale = 10 ** decimals;
    const formatter = getNumberFormat(locale, { useGrouping: !invariant, minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    if (formatter.format(units / scale) !== raw) return null;
    return { value: units / scale, format: (value: number) => formatter.format(value) + suffix };
};

const getCountUpValue = (value: CountUpValue, timestamp: number, endTime: number): number => {
    const duration = Math.max(0, endTime - value.startedAt);
    const progress = duration === 0 ? 1 : Math.min(1, Math.max(0, (timestamp - value.startedAt) / duration));
    const easedProgress = 1 - (1 - progress) ** 3;
    return value.fromValue + (value.targetValue - value.fromValue) * easedProgress;
};

const stopHeaderStatsCountUp = (container: HTMLElement): void => running.get(container)?.();

const animateHeaderStatsCountUp = (container: HTMLElement): void => {
    stopHeaderStatsCountUp(container);
    if (container.ownerDocument.visibilityState !== 'visible' || isReducedAnimationScope(container)) return;
    const duration = COUNT_UP_DURATION_MS;
    const startTime = getPerformance().now();
    const endTime = startTime + duration;
    const values = new Map<HTMLElement, CountUpValue>();
    for (const element of dom.resolveAll('.ui-page-header-stats__card[aria-hidden="false"]:not(.ui-page-header-stats__card--suppressed) .stat-value', container)) {
        if (!(element instanceof HTMLElement)) continue;
        const text = element.innerText.trim();
        const counter = resolveCounter(text);
        values.set(element, { sourceText: element.textContent ?? '', fromValue: 0, targetValue: counter?.value ?? 0, startedAt: startTime, format: counter?.format ?? null });
    }
    if (![...values.values()].some((value) => value.format !== null)) return;
    let frame = 0;
    const stop = (): void => {
        getCancelAnimationFrame()(frame);
        running.delete(container);
        for (const element of values.keys()) element.removeAttribute('data-count-up');
    };
    const update = (timestamp: number): void => {
        if (timestamp >= endTime || !container.isConnected) return stop();
        for (const [element, value] of values) {
            if (!container.contains(element)) {
                element.removeAttribute('data-count-up');
                values.delete(element);
                continue;
            }
            const sourceText = element.textContent ?? '';
            if (sourceText !== value.sourceText) {
                const counter = resolveCounter(sourceText.trim());
                if (!counter) {
                    element.removeAttribute('data-count-up');
                    value.sourceText = sourceText;
                    value.format = null;
                    continue;
                }
                value.fromValue = value.format ? getCountUpValue(value, timestamp, endTime) : 0;
                value.targetValue = counter.value;
                value.startedAt = timestamp;
                value.sourceText = sourceText;
                value.format = counter.format;
            }
            if (value.format) syncAttributeValue(element, 'data-count-up', value.format(getCountUpValue(value, timestamp, endTime)));
        }
        if (!values.size) return stop();
        frame = getRequestAnimationFrame()(update);
    };
    running.set(container, stop);
    for (const [element, value] of values) {
        if (value.format) syncAttributeValue(element, 'data-count-up', value.format(0));
    }
    frame = getRequestAnimationFrame()(update);
};

export { animateHeaderStatsCountUp, stopHeaderStatsCountUp };
