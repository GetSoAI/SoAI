/* SoAI - Settings feature quota modal markup [frontend/assets/ts/features/settings/apikeys/quotaModalMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { renderConfigurationField } from '@core/forms/configurationFieldMarkup.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderModalFooterActionButton, renderModalFooterCloseButton } from '@core/modals/footerButtons.ts';
import { renderDynamicSplitModalFooterContent } from '@core/modals/scaffold.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import type { ApiKey, ApiKeyQuotaSummary } from '@core/settings/contracts.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { renderFieldErrorMarkup } from '@core/ui/forms/fieldError.ts';
import type { ApiKeyQuotaEditorData } from '@core/api/contracts/apiKeyQuotaContracts.ts';
import { renderEmptyState } from '@core/ui/emptyState.ts';
import { renderStandardDropdownSelectControl } from '@core/ui/dropdown/selectControl.ts';
import { QUOTA_WINDOWS } from '@core/settings/quotaWindows.ts';
import { renderQuotaWindowStatus } from '@features/settings/apikeys/quotaPresentation.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import type { ApiKeysManagerHost } from '@features/settings/apikeys/types.ts';

const resolveQuotaModeLabel = (mode: 'none' | 'tokens' | 'requests'): string => {
    switch (mode) {
        case 'none':
            return i18n.t('settings.apiKeys.quota.mode.none');
        case 'tokens':
            return i18n.t('settings.apiKeys.quota.mode.tokens');
        case 'requests':
            return i18n.t('settings.apiKeys.quota.mode.requests');
        default: {
            const exhaustive: never = mode;
            throw new Error(`Unhandled quota mode: ${exhaustive}`);
        }
    }
};

const renderApiKeyQuotaStatusPreview = (host: { api: Pick<ApiKeysManagerHost['api'], 'sanitizeHtml' | 'sanitizeAttribute'> }, summary: ApiKeyQuotaSummary): TrustedHtml => {
    const unit = summary.status.unit;
    if (unit !== 'tokens' && unit !== 'requests') {
        return renderEmptyState({ title: i18n.t('settings.apiKeys.quota.noneConfigured'), className: 'ui-empty-state--simple' });
    }
    const nowTs = serverEpochMs();
    const blocks = QUOTA_WINDOWS.map((windowName) => renderQuotaWindowStatus(host.api, summary.status, windowName, nowTs))
        .filter(Boolean)
        .join('');
    return blocks ? toTrustedUiHtml(`<div class="api-key-quota-grid">${blocks}</div>`) : renderEmptyState({ title: i18n.t('settings.apiKeys.quota.noneConfigured'), className: 'ui-empty-state--simple' });
};

interface QuotaModalUsers {
    users: ReadonlyArray<{ id: number; username: string }>;
    assignedUserId: number | null;
}

const buildApiKeyQuotaModalBody = (host: ApiKeysManagerHost, key: ApiKey, summary: ApiKeyQuotaEditorData, modalId: string, userAssignment: QuotaModalUsers | null): TrustedHtml => {
    const fieldId = (token: string): string => modalUiId(modalId, token);
    const selectField = (token: string, label: string, hint: string, options: TrustedHtml): TrustedHtml => renderConfigurationField({ modalId, token, label, hint, control: toTrustedUiHtml(renderStandardDropdownSelectControl(uiHtml`<select id="${uiAttr(fieldId(token))}" class="form-input">${options}</select>`.html)) });
    const modes: readonly ApiKeyQuotaSummary['config']['mode'][] = ['none', 'tokens', 'requests'];
    const mode = selectField('mode', i18n.t('settings.apiKeys.quota.modal.modeLabel'), i18n.t('settings.apiKeys.quota.modal.modeHelp'), joinUiHtml(modes.map((value) => uiHtml`<option value="${uiAttr(value)}"${uiAttributes({ selected: value === summary.config.mode })} data-modal-localize="text">${resolveQuotaModeLabel(value)}</option>`)));
    const assigned = userAssignment?.assignedUserId ?? null;
    const users = userAssignment?.users ?? [];
    const assignment = userAssignment
        ? selectField(
              'assigned-user',
              i18n.t('settings.apiKeys.quota.modal.assignedUserLabel'),
              i18n.t('settings.apiKeys.quota.modal.assignedUserHelp'),
              uiHtml`
        <option value="" data-modal-localize="text">${i18n.t('settings.apiKeys.quota.modal.assignedUserNone')}</option>
        ${assigned !== null && !users.some((user) => user.id === assigned) ? uiHtml`<option value="${uiAttr(assigned)}" selected>#${assigned}</option>` : EMPTY_UI_HTML}
        ${joinUiHtml(users.map((user) => uiHtml`<option value="${uiAttr(user.id)}"${uiAttributes({ selected: user.id === assigned })}>${user.username}</option>`))}`
          )
        : EMPTY_UI_HTML;

    const limitPlaceholder = i18n.t('settings.apiKeys.quota.modal.unlimitedPlaceholder');
    const windowPlaceholder = i18n.t('settings.apiKeys.quota.modal.windowHoursPlaceholder');
    const numeric = (token: string, label: string, value: number | null | undefined, placeholder: string, hint?: string): TrustedHtml => renderConfigurationField({ modalId, token, label, hint, control: uiHtml`<input id="${uiAttr(fieldId(token))}" type="number" min="1" step="1" class="form-input" value="${uiAttr(value ?? '')}" placeholder="${uiAttr(placeholder)}" data-modal-localize="placeholder">${renderFieldErrorMarkup(fieldId(`${token}-error`))}` });

    return uiHtml`<div class="api-key-quota-modal-key-header"><span class="api-key-label">${key.label || i18n.t('settings.apiKeys.keyItem.prefix')}</span><span class="api-key-prefix"><code>${key.prefix || ''}...</code></span></div>
        <p class="form-help" data-modal-localize="text">${i18n.t('settings.apiKeys.quota.modal.saveResetsUsage')}</p>
        <div id="${uiAttr(fieldId('save-notice'))}" class="form-disclaimer form-disclaimer-error" role="alert" data-presence data-presence-atomic hidden></div>
        <div class="api-key-quota-modal-status">${renderApiKeyQuotaStatusPreview(host, summary)}</div>
        <div class="configuration-field-grid">
            ${assignment}${mode}
            <div id="${uiAttr(fieldId('limits'))}" class="configuration-field-grid">
                <div>
                    <div class="configuration-field-grid ui-modal-grid">
                        ${numeric('hourly-limit', i18n.t('settings.apiKeys.quota.windows.hourly'), summary.config.hourly?.limitUnits, limitPlaceholder)}
                        ${numeric('hourly-window', windowPlaceholder, summary.config.hourly?.windowHours, windowPlaceholder)}
                    </div>
                    <p class="form-help" data-modal-localize="text">${i18n.t('settings.apiKeys.quota.modal.hourlyHelp')}</p>
                </div>
                ${numeric('daily-limit', i18n.t('settings.apiKeys.quota.windows.daily'), summary.config.daily?.limitUnits, limitPlaceholder, i18n.t('settings.apiKeys.quota.modal.dailyHelp'))}
                ${numeric('weekly-limit', i18n.t('settings.apiKeys.quota.windows.weekly'), summary.config.weekly?.limitUnits, limitPlaceholder, i18n.t('settings.apiKeys.quota.modal.weeklyHelp'))}
                ${numeric('monthly-limit', i18n.t('settings.apiKeys.quota.windows.monthly'), summary.config.monthly?.limitUnits, limitPlaceholder, i18n.t('settings.apiKeys.quota.modal.monthlyHelp'))}
            </div>
        </div>`;
};

const buildApiKeyQuotaModalFooter = (modalId: string): TrustedHtml => {
    const closeLabel = i18n.t('common.close');
    const saveLabel = i18n.t('common.save');

    return renderDynamicSplitModalFooterContent({
        left: renderModalFooterCloseButton({ modalId, text: closeLabel }),
        right: renderModalFooterActionButton({
            id: modalUiId(modalId, 'save'),
            text: saveLabel,
            variant: 'accent'
        })
    });
};

export { buildApiKeyQuotaModalBody, buildApiKeyQuotaModalFooter, renderApiKeyQuotaStatusPreview };
export type { QuotaModalUsers };
