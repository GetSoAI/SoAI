/* SoAI - Section header buttons [frontend/assets/ts/core/ui/sectionButton.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TrustedHtml } from '@core/security/public.ts';
import { uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';

type SectionButtonTarget = { action: string; control?: never } | { control: string; action?: never };

type SectionButtonOptions = SectionButtonTarget & {
    id: string;
    label: string;
    icon: IconName | TrustedHtml;
    variant?: 'ui-round-button--neutral' | 'ui-round-button--dark' | 'ui-round-button--success' | 'ui-round-button--delete';
    pressed?: boolean;
    hidden?: boolean;
};

const renderSectionButton = (options: SectionButtonOptions): TrustedHtml => {
    const icon = typeof options.icon === 'string' ? getIconSync(options.icon, { size: 14, strokeWidth: 1.8 }) : options.icon;
    const state = uiAttributes({ 'data-action': options.action, 'data-section-control': options.control, 'aria-pressed': options.pressed === undefined ? undefined : String(options.pressed), hidden: options.hidden === true });
    return uiHtml`<button type="button" data-presence class="ui-round-button ui-round-button--inline ${uiAttr(options.variant ?? 'ui-round-button--neutral')}" id="${uiAttr(options.id)}" aria-label="${uiAttr(options.label)}" data-tooltip="${uiAttr(options.label)}"${state}>${icon}</button>`;
};

export { renderSectionButton };
