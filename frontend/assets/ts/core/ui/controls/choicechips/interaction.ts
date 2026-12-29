/* SoAI - Delegated choice-chip interaction [frontend/assets/ts/core/ui/controls/choicechips/interaction.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { resolveDataActionElement } from '@core/dom/dataAction.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { resolveInlineArrowStep } from '@core/layout/direction.ts';

const availableChoices = (group: Element): HTMLButtonElement[] => Array.from(dom.resolveAll('button[data-choice-value]', group)).filter((element): element is HTMLButtonElement => element instanceof HTMLButtonElement && element.closest('[data-choice-group]') === group && element.getAttribute('aria-disabled') !== 'true' && isAvailableFocusTarget(element));

const handleChoiceChipEvent = (event: Event, root: Element, action: string, select: (value: string) => boolean, focusOptions: FocusOptions = { preventScroll: true }): boolean => {
    if (event.defaultPrevented) return false;
    const button = resolveDataActionElement(event.target, root);
    if (!(button instanceof HTMLButtonElement) || button.dataset.action !== action) return false;
    const group = button.closest('[data-choice-group]');
    if (!group || !root.contains(group)) return false;
    const choices = availableChoices(group);
    let index = choices.indexOf(button);
    if (index < 0) return false;
    if (event instanceof KeyboardEvent) {
        if (event.altKey || event.ctrlKey || event.metaKey) return false;
        const inlineStep = resolveInlineArrowStep(event.key, group);
        if (event.key === 'Home') index = 0;
        else if (event.key === 'End') index = choices.length - 1;
        else if (inlineStep || event.key === 'ArrowDown' || event.key === 'ArrowUp') index = (index + (inlineStep || (event.key === 'ArrowDown' ? 1 : -1)) + choices.length) % choices.length;
        else return false;
        event.preventDefault();
    } else if (event.type !== 'click') return false;
    const value = choices[index]?.dataset['choiceValue'];
    const groupId = group.getAttribute('data-choice-group');
    if (value === undefined || !select(value)) return false;
    const currentGroup = Array.from(dom.resolveAll('[data-choice-group]', root)).find((element) => element.getAttribute('data-choice-group') === groupId);
    availableChoices(currentGroup ?? group)
        .find((element) => element.dataset['choiceValue'] === value && root.contains(element))
        ?.focus(focusOptions);
    return true;
};

export { handleChoiceChipEvent };
