/* SoAI - Shared previous and next page controls [frontend/assets/ts/core/ui/controls/pageNavigation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import type { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';

interface PageNavigationButton {
    readonly action: string;
    readonly label: string;
    readonly disabled: boolean;
    readonly className?: string;
}

const renderPageNavigationButtons = (previous: PageNavigationButton, next: PageNavigationButton, getIcon: typeof getIconSync): TrustedHtml => {
    const renderButton = (button: PageNavigationButton, icon: 'chevron-left' | 'chevron-right'): TrustedHtml => uiHtml`<button type="button" class="${uiAttr(`ui-icon-button ui-variant-neutral${button.className ? ` ${button.className}` : ''}`)}" data-action="${uiAttr(button.action)}" ${uiAttributes({ disabled: button.disabled })} ${renderLabelAttributes(button.label)}>${renderIconSlot(getIcon(icon, { size: 14, strokeWidth: 1.5 }))}</button>`;
    return uiHtml`${renderButton(previous, 'chevron-left')}${renderButton(next, 'chevron-right')}`;
};

export { renderPageNavigationButtons };
