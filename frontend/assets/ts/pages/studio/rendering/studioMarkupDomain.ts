/* SoAI - Studio markup over shared WebUI control primitives [frontend/assets/ts/pages/studio/rendering/studioMarkupDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderRoundActions } from '@core/roundActionMenu.ts';
import { renderLabelAttributes, toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import type { StudioActionId } from '@pages/studio/actions.ts';

const icon = (name: IconName, size = 16, strokeWidth = 1.5): TrustedHtml => getIconSync(name, { size, strokeWidth, attributes: { 'aria-hidden': 'true', focusable: 'false' } });
const iconSlot = (name: IconName, size = 16, strokeWidth = 1.5): TrustedHtml => renderIconSlot(icon(name, size, strokeWidth));

interface StudioButtonOptions {
    readonly action?: StudioActionId;
    readonly variant?: 'neutral' | 'accent' | 'ghost' | 'danger' | 'success';
    readonly icon?: IconName;
    readonly small?: boolean;
    readonly className?: string;
    readonly tooltip?: string;
    readonly attributes?: TrustedHtml;
}

const button = (label: string, options: StudioButtonOptions = {}): TrustedHtml => {
    const classes = `ui-button ui-variant-${options.variant ?? 'neutral'}${options.small ? ' ui-button--sm' : ''}${options.className ? ` ${options.className}` : ''}`;
    return uiHtml`<button type="button" class="${uiAttr(classes)}" ${uiAttributes({ 'data-action': options.action ?? null })} ${renderLabelAttributes({ ariaLabel: label, tooltip: options.tooltip ?? label })} ${options.attributes ?? EMPTY_UI_HTML}>${options.icon ? iconSlot(options.icon, options.small ? 14 : 16) : EMPTY_UI_HTML}<span>${label}</span></button>`;
};

const iconButton = (name: IconName, label: string, action: StudioActionId, className = '', size = 16, attributes: TrustedHtml = EMPTY_UI_HTML): TrustedHtml => uiHtml`<button type="button" class="${uiAttr(`ui-icon-button ui-variant-neutral${className ? ` ${className}` : ''}`)}" data-action="${action}" ${renderLabelAttributes(label)} ${attributes}>${iconSlot(name, size)}</button>`;

const cancellationControlState = (allowed: boolean, cancellable: boolean): { disabled: boolean; 'aria-description': string | null } => ({
    disabled: !allowed || !cancellable,
    'aria-description': allowed ? null : i18n.t('studio.blocking.notAllowed')
});

type StudioRoundVariant = 'edit' | 'success' | 'violet' | 'delete' | 'neutral' | 'dark' | 'stop' | 'settings' | 'modal-close' | 'run-now';

const roundButton = (variant: StudioRoundVariant, name: IconName, label: string, action: StudioActionId, options: { className?: string; attributes?: TrustedHtml; strokeWidth?: number; menuOrder?: number } = {}): TrustedHtml => uiHtml`<button type="button" class="${uiAttr(`ui-round-button ui-round-button--inline ui-round-button--${variant}${options.className ? ` ${options.className}` : ''}`)}" data-action="${action}" ${uiAttributes({ 'data-page-actions-menu-order': options.menuOrder })} ${renderLabelAttributes(label)} ${options.attributes ?? EMPTY_UI_HTML}>${iconSlot(name, 14, options.strokeWidth ?? 1.5)}</button>`;

const outputActions = (actions: TrustedHtml): TrustedHtml => uiHtml`<div class="studio-output-actions">${toTrustedUiHtml(renderRoundActions(actions.html))}</div>`;

const overlayChip = (content: TrustedHtml, tone: '' | 'error' | 'violet' | 'orange' = '', tooltip: string | null = null): TrustedHtml => uiHtml`<span class="studio-output-relation" ${uiAttributes({ 'data-tone': tone || null, 'data-tooltip': tooltip })}>${content}</span>`;

const chipLabel = (text: string): TrustedHtml => uiHtml`<span class="studio-output-relation-label u-truncate">${text}</span>`;

interface StudioFormGroupOptions {
    readonly label?: string;
    readonly labelFor?: string;
    readonly labelId?: string;
    readonly labelExtra?: TrustedHtml;
    readonly body: TrustedHtml;
    readonly help?: string;
    readonly error?: string;
    readonly presenceControl?: boolean;
}

const formGroup = (name: string, options: StudioFormGroupOptions): TrustedHtml => {
    const label = options.label === undefined ? EMPTY_UI_HTML : uiHtml`<div class="studio-field-label-row"><label ${uiAttributes({ for: options.labelFor ?? null, id: options.labelId ?? null })}>${options.label}</label>${options.labelExtra ?? EMPTY_UI_HTML}</div>`;
    const help = options.help ?? '';
    const error = options.error ?? '';
    return uiHtml`<div class="form-group" data-field="${uiAttr(name)}" ${uiAttributes({ 'data-presence-control': options.presenceControl === true })}>${label}${options.body}<div class="form-help" id="${uiAttr(`studio-${name}-help`)}" data-studio-ref="${uiAttr(`${name}-help`)}" data-presence ${uiAttributes({ hidden: help === '' })}>${help}</div><div class="form-field-error" id="${uiAttr(`studio-${name}-error`)}" data-studio-ref="${uiAttr(`${name}-error`)}" data-presence ${uiAttributes({ hidden: error === '' })}>${error}</div></div>`;
};

interface StudioSelectOption {
    readonly value: string;
    readonly label: string;
    readonly selected?: boolean;
    readonly disabled?: boolean;
}

const selectOptions = (options: readonly StudioSelectOption[]): TrustedHtml => joinUiHtml(options.map((option) => uiHtml`<option value="${uiAttr(option.value)}" ${uiAttributes({ selected: option.selected === true, disabled: option.disabled === true })}>${option.label}</option>`));

const optionGroup = (label: string, options: readonly StudioSelectOption[]): TrustedHtml => (options.length ? uiHtml`<optgroup label="${uiAttr(label)}">${selectOptions(options)}</optgroup>` : EMPTY_UI_HTML);

const select = (id: string, body: TrustedHtml, disabled = false, describedBy: string | null = null): TrustedHtml => uiHtml`<span class="dropdown-select"><select id="${uiAttr(id)}" class="form-input" ${uiAttributes({ disabled, 'aria-describedby': describedBy })}>${body}</select></span>`;

const readonlyValue = (value: string): TrustedHtml => uiHtml`<div class="studio-readonly-value"><span>${value}</span></div>`;

const loadingRow = (text: string, className = ''): TrustedHtml => uiHtml`<div class="${uiAttr(`loading-container${className ? ` ${className}` : ''}`)}" role="status" aria-live="polite"><span class="loading-spinner" aria-hidden="true"></span><span class="loading-text">${text}</span></div>`;

const statusBadge = (label: string, tone: string, hidden = false, extraClass = ''): TrustedHtml => uiHtml`<span class="${uiAttr(`ui-status-badge ${tone}${extraClass ? ` ${extraClass}` : ''}`)}" data-studio-ref="pill" data-presence ${uiAttributes({ hidden })}>${label}</span>`;

export { button, cancellationControlState, chipLabel, formGroup, icon, iconButton, iconSlot, loadingRow, optionGroup, outputActions, overlayChip, readonlyValue, roundButton, select, selectOptions, statusBadge };
export type { StudioSelectOption };
