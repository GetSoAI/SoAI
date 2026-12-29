/* SoAI - Controlled choice-chip rendering [frontend/assets/ts/core/ui/controls/choicechips/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';

interface ChoiceChip {
    readonly value: string;
    readonly content: TrustedHtml;
    readonly ariaLabel: string;
    readonly tooltip?: string;
    readonly disabled?: boolean;
}

interface ChoiceChipsOptions {
    readonly labelledBy: string;
    readonly action: string;
    readonly choices: readonly ChoiceChip[];
    readonly selectedValue: string | null;
    readonly groupClassName?: string;
    readonly chipClassName?: string;
}

const renderChoiceChipButtons = (options: Omit<ChoiceChipsOptions, 'labelledBy' | 'groupClassName'>): TrustedHtml => {
    const values = new Set(options.choices.map((choice) => choice.value));
    if (values.size !== options.choices.length || options.choices.some((choice) => !choice.value)) throw new Error('Choice values must be nonempty and unique');
    const selected = options.choices.find((choice) => choice.value === options.selectedValue);
    if (options.selectedValue !== null && (!selected || selected.disabled)) throw new Error('Selected choice must be enabled and present');
    const tabValue = options.selectedValue ?? options.choices.find((choice) => !choice.disabled)?.value;
    const chips = options.choices.map((choice) => {
        const checked = choice.value === options.selectedValue;
        const disabled = choice.disabled === true;
        return uiHtml`<button type="button" class="${uiAttr(`ui-button ui-variant-neutral ui-choice-chip ${options.chipClassName ?? ''}${checked ? ' is-selected' : ''}`)}" role="radio" aria-checked="${checked}" ${uiAttributes({ disabled, 'aria-disabled': String(disabled), tabindex: !disabled && choice.value === tabValue ? 0 : -1 })} data-action="${uiAttr(options.action)}" data-choice-value="${uiAttr(choice.value)}" ${renderLabelAttributes({ ariaLabel: choice.ariaLabel, tooltip: choice.tooltip })}>${choice.content}</button>`;
    });
    return joinUiHtml(chips);
};

const renderChoiceChips = (options: ChoiceChipsOptions): TrustedHtml => uiHtml`<div class="${uiAttr(`ui-choice-chips ${options.groupClassName ?? ''}`)}" role="radiogroup" aria-labelledby="${uiAttr(options.labelledBy)}" data-choice-group="${uiAttr(options.labelledBy)}">${renderChoiceChipButtons(options)}</div>`;

export { renderChoiceChipButtons, renderChoiceChips };
export type { ChoiceChip, ChoiceChipsOptions };
