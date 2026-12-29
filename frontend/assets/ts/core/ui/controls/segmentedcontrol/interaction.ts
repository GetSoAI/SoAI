/* SoAI - Delegated segmented-control interaction [frontend/assets/ts/core/ui/controls/segmentedcontrol/interaction.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveDataActionElement } from '@core/dom/dataAction.ts';
import { resolveInlineArrowStep } from '@core/layout/direction.ts';
import { segmentedOptions } from '@core/ui/controls/segmentedcontrol/view.ts';

const handleSegmentedControlEvent = (event: Event, root: Element, action: string, select: (value: string, option: HTMLButtonElement) => void): boolean => {
    if (event.defaultPrevented) return false;
    const option = resolveDataActionElement(event.target, root);
    if (!(option instanceof HTMLButtonElement) || option.dataset.action !== action) return false;
    const control = option.closest('.ui-segmented-control');
    if (!control || !root.contains(control)) return false;
    const options = segmentedOptions(control);
    let index = options.indexOf(option);
    if (index < 0) return false;
    if (event instanceof KeyboardEvent) {
        if (event.altKey || event.ctrlKey || event.metaKey) return false;
        const step = resolveInlineArrowStep(event.key, control);
        if (event.key === 'Home') index = 0;
        else if (event.key === 'End') index = options.length - 1;
        else if (step !== 0) index = (index + step + options.length) % options.length;
        else return false;
        event.preventDefault();
    } else if (event.type !== 'click') return false;
    const target = options[index];
    const value = target?.dataset['segmentedValue'];
    if (!target || value === undefined) return false;
    select(value, target);
    if (event instanceof KeyboardEvent) target.focus({ preventScroll: true });
    return true;
};

export { handleSegmentedControlEvent };
