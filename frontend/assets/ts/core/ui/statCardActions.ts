/* SoAI - Shared stat card controls [frontend/assets/ts/core/ui/statCardActions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import type { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';

interface StatCardActions {
    getIconSync: typeof getIconSync;
    buttons?: TrustedHtml;
    collapsed?: boolean;
    link?: { href: string; label: string; type?: string; describedBy?: string } | undefined;
}

export const renderStatCardActions = ({ getIconSync, buttons = EMPTY_UI_HTML, collapsed = false, link }: StatCardActions): TrustedHtml => {
    if (!buttons.html && !link) return EMPTY_UI_HTML;
    let externalLink = EMPTY_UI_HTML;
    if (link) {
        const icon = renderIconSlot(getIconSync('external-link', { size: 14, attributes: { 'aria-hidden': 'true', focusable: 'false' } }));
        const attributes = uiAttributes({ 'data-href': link.href, 'data-external-link-type': link.type, 'aria-describedby': link.describedBy });
        externalLink = uiHtml`<button type="button" class="ui-round-button ui-round-button--neutral external-link-confirmation"${renderLabelAttributes(link.label)}${attributes}>${icon}</button>`;
    }
    return uiHtml`<div class="ui-page-header-stats__card-action" data-presence data-presence-atomic${uiAttributes({ hidden: collapsed })}>${buttons}${externalLink}</div>`;
};
