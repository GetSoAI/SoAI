/* SoAI - Settings record commands [frontend/assets/ts/core/settings/recordActions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderPageActionButton } from '@core/routing/pages/basepagelayout/view.ts';
import type { HeaderActionVariant } from '@core/routing/pages/pagetypes/public.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';

interface SettingsRecordAction {
    action: string;
    label: string;
    icon: IconName;
    variant?: HeaderActionVariant;
    className?: string;
    disabled?: boolean;
    disabledLabel?: string;
    attributes?: Record<string, string | number | null>;
}

const renderSettingsRecordActions = (actions: readonly SettingsRecordAction[], leading?: TrustedHtml, trigger: 'round' | 'button' = 'round'): TrustedHtml => {
    const single = trigger === 'round' && actions.length === 1 && !leading;
    if (!actions.length && !leading) return EMPTY_UI_HTML;
    const commands = actions.map(({ action, label, icon, variant = 'ui-variant-neutral', className = '', disabled = false, disabledLabel, attributes }) => {
        const ariaLabel = disabled && disabledLabel ? disabledLabel : label;
        const state = { ...attributes, 'data-action': action, disabled, 'aria-disabled': String(disabled), tabindex: disabled ? -1 : null };
        if (single) {
            const tone = variant === 'ui-variant-danger' ? 'delete' : 'neutral';
            const classes = `ui-round-button ui-round-button--inline ui-round-button--${tone} ${className}`.trim();
            return uiHtml`<button type="button" class="${uiAttr(classes)}" data-collection-focus-key="actions" ${renderLabelAttributes(ariaLabel)}${uiAttributes(state)}>${renderIconSlot(getIconSync(icon === 'delete' ? 'close' : icon, { size: 14 }))}</button>`;
        }
        return renderPageActionButton({ type: 'button', variant, class: className, ariaLabel, attributes: state, content: uiHtml`${renderIconSlot(getIconSync(icon))}<span data-button-text>${label}</span>` });
    });
    if (single) return joinUiHtml(commands);
    const triggerClass = trigger === 'button' ? 'ui-button ui-variant-neutral' : 'ui-round-button ui-round-button--inline ui-round-button--neutral';
    const icon = getIconSync('ellipsis', trigger === 'button' ? { size: 20, strokeWidth: 1.5 } : { size: 14 });
    return uiHtml`<div class="round-action-menu" data-presence-atomic><button type="button" class="${uiAttr(triggerClass)}" data-round-action-trigger data-collection-focus-key="actions" aria-haspopup="true" aria-expanded="false" ${renderLabelAttributes(i18n.t('header.actions.moreActions'))}>${renderIconSlot(icon)}</button><div class="page-actions__menu">${leading ?? EMPTY_UI_HTML}${joinUiHtml(commands)}</div></div>`;
};

export { renderSettingsRecordActions };
export type { SettingsRecordAction };
