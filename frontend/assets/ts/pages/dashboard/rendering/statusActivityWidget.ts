/* SoAI - Dashboard page status activity widget [frontend/assets/ts/pages/dashboard/rendering/statusActivityWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { CheckerboardClassName } from '@core/dom/checkerboardAssignment.ts';
import { dom } from '@core/dom/dom.ts';
import { narrowHTMLElement } from '@core/dom/narrowElement.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { applyTextContent } from '@core/dom/textContent.ts';
import type { DashboardHost } from '@core/edition/dashboardContribution.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';

type StatusActivitySlotState = 'offline' | 'idle' | 'current' | 'complete';

interface StatusActivitySlotModel {
    state: StatusActivitySlotState;
    level: number;
    failureLevel: number;
    tooltip: string;
}

interface StatusActivityCardModel {
    totalLabel: string;
    asideLabel: string;
    asideValue: string;
    asideTooltip: string;
    asideTone: 'error' | 'tertiary';
    asideVisible: boolean;
    slots: readonly StatusActivitySlotModel[];
    ticks: readonly string[];
    note: string;
}

interface StatusActivityCardElements {
    root: HTMLElement;
    totalValue: HTMLElement;
    totalLabel: HTMLElement;
    aside: HTMLElement;
    asideValue: HTMLElement;
    asideLabel: HTMLElement;
    slots: readonly { slot: HTMLElement; bar: HTMLElement }[];
    note: HTMLElement;
    ticks: readonly HTMLElement[];
}

const STATUS_ACTIVITY_TICK_SLOTS: readonly number[] = [0, 6, 12, 23];

const createStatusActivityElement = (host: DashboardHost, tag: string, className: string, label: string): HTMLElement => narrowHTMLElement(host.createElement(tag, { className }), label);

const createStatusActivityStat = (host: DashboardHost, className: string, valueClassName: string): { group: HTMLElement; value: HTMLElement; label: HTMLElement } => {
    const group = createStatusActivityElement(host, 'div', className, 'status activity stat');
    const value = createStatusActivityElement(host, 'span', valueClassName, 'status activity value');
    value.dir = 'auto';
    const label = createStatusActivityElement(host, 'span', 'ui-mini-stat-strip__label', 'status activity label');
    group.append(value, label);
    return { group, value, label };
};

const buildStatusActivityCard = (host: DashboardHost, series: 'requests' | 'tokens', checkerboardClass: CheckerboardClassName, slotCount: number): StatusActivityCardElements => {
    const root = narrowHTMLElement(host.createElement('div', { className: 'status-activity ui-mini-stat-strip', dataset: { series } }), 'status activity');
    const card = createStatusActivityElement(host, 'div', `ui-mini-stat-strip__card ${checkerboardClass}`, 'status activity card');
    const head = createStatusActivityElement(host, 'div', 'status-activity__head', 'status activity head');
    const total = createStatusActivityStat(host, 'status-activity__total', 'status-value ui-mini-stat-strip__value');
    const aside = createStatusActivityStat(host, 'status-activity__aside', 'status-value ui-mini-stat-strip__value');
    head.append(total.group, aside.group);
    const bars = createStatusActivityElement(host, 'div', 'status-activity__bars', 'status activity bars');
    const slots = Array.from({ length: slotCount }, () => {
        const slot = createStatusActivityElement(host, 'div', 'status-activity__slot', 'status activity slot');
        const bar = createStatusActivityElement(host, 'div', 'status-activity__bar', 'status activity bar');
        slot.append(bar);
        bars.append(slot);
        return { slot, bar };
    });
    const note = createStatusActivityElement(host, 'span', 'status-activity__note', 'status activity note');
    bars.append(note);
    const axis = createStatusActivityElement(host, 'div', 'status-activity__axis', 'status activity axis');
    axis.setAttribute('aria-hidden', 'true');
    const ticks = STATUS_ACTIVITY_TICK_SLOTS.map(() => createStatusActivityElement(host, 'span', 'status-activity__tick', 'status activity tick'));
    axis.append(...ticks);
    card.append(head, bars, axis);
    root.append(card);
    return { root, totalValue: total.value, totalLabel: total.label, aside: aside.group, asideValue: aside.value, asideLabel: aside.label, slots, note, ticks };
};

const patchStatusActivityCard = (elements: StatusActivityCardElements, model: StatusActivityCardModel): void => {
    applyTextContent(elements.totalLabel, model.totalLabel);
    applyTextContent(elements.asideLabel, model.asideLabel);
    setTooltipText(elements.aside, model.asideTooltip);
    syncAttributeValue(elements.aside, 'data-tone', model.asideTone);
    syncAttributeValue(elements.aside, 'hidden', model.asideVisible ? null : '');
    elements.slots.forEach(({ slot, bar }, index): void => {
        const slotModel = model.slots[index];
        if (!slotModel) throw new Error('Dashboard status activity slot model missing');
        syncAttributeValue(slot, 'data-state', slotModel.state);
        dom.setStyle(slot, '--status-activity-failure-level', slotModel.failureLevel > 0 ? String(slotModel.failureLevel / 10) : null);
        dom.setStyle(bar, '--status-activity-level', `${String(slotModel.level)}%`);
        setTooltipText(slot, slotModel.tooltip);
    });
    elements.ticks.forEach((tick, index): void => {
        applyTextContent(tick, model.ticks[index] ?? '');
    });
    applyTextContent(elements.note, model.note);
};

export { buildStatusActivityCard, patchStatusActivityCard, STATUS_ACTIVITY_TICK_SLOTS };
export type { StatusActivityCardElements, StatusActivityCardModel, StatusActivitySlotModel, StatusActivitySlotState };
