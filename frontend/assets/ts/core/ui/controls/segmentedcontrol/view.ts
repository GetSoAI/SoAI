/* SoAI - Segmented control rendering and selection sync [frontend/assets/ts/core/ui/controls/segmentedcontrol/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { animatePresenceMorph, isPresenceExiting, isPresenceMorphing, measurePresenceSize, setPresenceHidden, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';

interface SegmentedControlOption {
    readonly value: string;
    readonly label: string;
    readonly id?: string;
    readonly controls?: string;
    readonly tooltip?: string;
    readonly trailing?: TrustedHtml;
    readonly hidden?: boolean;
}

interface SegmentedControlOptions {
    readonly menuOrder?: number;
    readonly name: string;
    readonly label: string;
    readonly action: string;
    readonly options: readonly SegmentedControlOption[];
    readonly selectedValue: string;
    readonly role: 'tablist' | 'radiogroup';
    readonly id?: string;
    readonly variant?: 'neutral' | 'accent' | 'danger' | 'warning' | 'success' | 'primary' | 'violet';
    readonly className?: string;
}

const SEGMENTED_MAX_OPTIONS = 4;

const renderSegmentedControl = (options: SegmentedControlOptions): TrustedHtml => {
    if (options.options.length < 2 || options.options.length > SEGMENTED_MAX_OPTIONS) throw new Error('Segmented controls hold two to four options');
    const visible = options.options.filter((option) => option.hidden !== true);
    const index = visible.findIndex((option) => option.value === options.selectedValue);
    if (index < 0) throw new Error('Segmented control selection must be one of its options');
    const tab = options.role === 'tablist';
    const items = options.options.map((option) => {
        const active = option.value === options.selectedValue;
        return uiHtml`<button type="button" class="ui-segmented-control__option" role="${tab ? 'tab' : 'radio'}" ${uiAttributes({ id: option.id ?? null, 'aria-controls': option.controls ?? null, 'aria-selected': tab ? String(active) : null, 'aria-checked': tab ? null : String(active), tabindex: active ? 0 : -1, hidden: option.hidden === true })} data-action="${uiAttr(options.action)}" data-segmented-value="${uiAttr(option.value)}" ${renderLabelAttributes({ ariaLabel: option.label, tooltip: option.tooltip ?? option.label })}><span class="ui-segmented-control__label">${option.label}</span>${option.trailing ?? EMPTY_UI_HTML}</button>`;
    });
    const className = `ui-segmented-control ui-variant-${options.variant ?? 'neutral'} ${options.className ?? ''}`.trim();
    return uiHtml`<div ${uiAttributes({ id: options.id ?? null, 'data-page-actions-menu-order': options.menuOrder ?? null })} class="${uiAttr(className)}" role="${options.role}" aria-label="${uiAttr(options.label)}" data-segmented="${uiAttr(options.name)}" data-segmented-count="${String(visible.length)}" data-segmented-index="${String(index)}"><span class="ui-segmented-control__thumb" aria-hidden="true"></span>${joinUiHtml(items)}</div>`;
};

const allSegmentedOptions = (control: Element): HTMLButtonElement[] => Array.from(dom.resolveAll('.ui-segmented-control__option', control)).filter((element): element is HTMLButtonElement => element instanceof HTMLButtonElement);

const segmentedOptions = (control: Element): HTMLButtonElement[] => allSegmentedOptions(control).filter((option) => !option.hidden);

const selectedSegmentedValue = (control: Element): string | null => allSegmentedOptions(control).find((option) => option.getAttribute('aria-selected') === 'true' || option.getAttribute('aria-checked') === 'true')?.dataset['segmentedValue'] ?? null;

const syncSegmentedControl = (control: HTMLElement, value: string): void => {
    const options = segmentedOptions(control);
    const index = options.findIndex((option) => option.dataset['segmentedValue'] === value);
    if (index < 0) throw new Error('Segmented control selection must be one of its options');
    syncAttributeValue(control, 'data-segmented-index', String(index));
    syncAttributeValue(control, 'data-segmented-count', String(options.length));
    const tab = control.getAttribute('role') === 'tablist';
    for (const option of allSegmentedOptions(control)) {
        const active = option.dataset['segmentedValue'] === value;
        syncAttributeValue(option, tab ? 'aria-selected' : 'aria-checked', String(active));
        syncAttributeValue(option, 'tabindex', active ? '0' : '-1');
    }
};

const morphSegmentedControl = (control: HTMLElement, change: () => void): void => {
    const from = measurePresenceSize(control);
    if (isPresenceMorphing(control)) stopPresenceAnimation(control);
    change();
    syncSelectedSegment(control);
    const to = measurePresenceSize(control);
    if (from !== null && to !== null) animatePresenceMorph(control, from, to, { fadeChildren: false });
};

const syncSelectedSegment = (control: HTMLElement): void => {
    const selected = selectedSegmentedValue(control);
    if (selected !== null) syncSegmentedControl(control, selected);
};

const setSegmentedElementShown = (control: HTMLElement, element: HTMLElement, shown: boolean, animate: boolean, beforeShow: (() => void) | null = null): void => {
    if (!animate) {
        beforeShow?.();
        setPresenceHidden(element, !shown, { animate: false });
        syncSelectedSegment(control);
        return;
    }
    setPresenceHidden(element, !shown, {
        visualOnly: true,
        wrap: (change) =>
            morphSegmentedControl(control, () => {
                beforeShow?.();
                change();
            })
    });
};

const setSegmentedOptionHidden = (control: HTMLElement, value: string, hidden: boolean, animate = true): void => {
    const option = allSegmentedOptions(control).find((candidate) => candidate.dataset['segmentedValue'] === value);
    if (option === undefined) return;
    if (hidden && option.dataset['segmentedValue'] === selectedSegmentedValue(control)) throw new Error('Segmented control cannot hide its selected option');
    setSegmentedElementShown(control, option, !hidden, animate);
};

const setSegmentedBadge = (badge: HTMLElement, text: string | null, animate: boolean): void => {
    const control = badge.closest('.ui-segmented-control');
    if (!(control instanceof HTMLElement)) {
        if (badge.hidden !== (text === null)) badge.hidden = text === null;
        if (text !== null) syncTextContent(badge, text);
        return;
    }
    if (text === null) {
        setSegmentedElementShown(control, badge, false, animate);
        return;
    }
    const commit = (value: string): void => {
        syncTextContent(badge, value);
    };
    if (badge.hidden || isPresenceExiting(badge)) {
        setSegmentedElementShown(control, badge, true, animate, () => replaceContentWithFade(badge, text, commit, badge.textContent, false));
        return;
    }
    if (animate) replaceContentWithFade(badge, text, (value) => morphSegmentedControl(control, () => commit(value)));
    else replaceContentWithFade(badge, text, commit, badge.textContent, false);
};

export { morphSegmentedControl, renderSegmentedControl, segmentedOptions, setSegmentedBadge, setSegmentedOptionHidden, syncSegmentedControl };
export type { SegmentedControlOption, SegmentedControlOptions };
