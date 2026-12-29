/* SoAI - Settings feature quota modal [frontend/assets/ts/features/settings/apikeys/quotaModal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiKeyQuotaEditorData } from '@core/api/contracts/apiKeyQuotaContracts.ts';
import { readApiErrorDetail } from '@core/api/errorPayloads.ts';
import { APIError } from '@core/apiError.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { requireButtonElement, requireInputElement, requireSelectElement } from '@core/dom/typedElements.ts';
import { FieldStateTracker } from '@core/forms/fieldStateTracker.ts';
import { i18n } from '@core/i18n/index.ts';
import { attachPendingOperationCloseGuard } from '@core/modals/closeGuard.ts';
import { createModalBusyState } from '@core/modals/modalBusyState.ts';
import { createModalElementResolver } from '@core/modals/modalElementResolver.ts';
import { requireModalPresenter } from '@core/modals/modalPresenter.ts';
import { runModalSession } from '@core/modals/modalSession.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import { createSaveController, SAVE_HEADER_PRIORITY_MODAL } from '@core/save/public.ts';
import type { ApiKey, ApiKeyQuotaMode } from '@core/settings/contracts.ts';
import { isNonNegativeInteger } from '@core/typeGuards.ts';
import { setControlDisabledStateForEach } from '@core/ui/controls/disabledState.ts';
import { setFieldErrorMessage } from '@core/ui/forms/fieldError.ts';
import { applyProgressWidths } from '@core/ui/progressWidths.ts';
import { API_KEYS_QUOTA_MODAL_ID } from '@features/settings/apikeys/constants.ts';
import { API_KEY_QUOTA_MODAL_BODY_CONTAINER_ID, API_KEY_QUOTA_MODAL_FOOTER_CONTAINER_ID, settingsApiKeyQuotaModalDefinition } from '@features/settings/apikeys/quotaModalDefinition.ts';
import { buildApiKeyQuotaModalBody, buildApiKeyQuotaModalFooter, type QuotaModalUsers } from '@features/settings/apikeys/quotaModalMarkup.ts';
import { buildQuotaUpdatePayload, QUOTA_LIMIT_FIELDS, quotaLimitValues, readQuotaLimit, validateQuotaDraft, type QuotaFieldError, type QuotaLimitField } from '@features/settings/apikeys/quotaModalPayload.ts';
import { settleSettingsCapability } from '@features/settings/capabilityAvailability.ts';
import type { ApiKeysManagerHost } from '@features/settings/apikeys/types.ts';

const MODAL_ID = API_KEYS_QUOTA_MODAL_ID;
const selector = (token: string): string => modalUiSelector(MODAL_ID, token);

const quotaError = (issue: QuotaFieldError, maximum: number): string => {
    switch (issue) {
        case 'number':
        case 'pair':
            return i18n.t('settings.apiKeys.quota.notifications.validationError');
        case 'maximum':
            return i18n.t('settings.apiKeys.quota.errors.hourlyMaximum', { maximum: i18n.formatNumber(maximum) });
        case 'order':
            return i18n.t('settings.apiKeys.quota.errors.windowOrder');
    }
};

const fetchUserAssignment = async (host: ApiKeysManagerHost, summary: ApiKeyQuotaEditorData): Promise<QuotaModalUsers | null> => {
    if (!host.api.isAdmin()) return null;
    const result = await settleSettingsCapability(host.api.listUsers);
    if (result.error) host.notifications.feedback.handle(result.error, 'API key assignment options');
    return result.succeeded && result.value ? { users: result.value, assignedUserId: summary.assignedUserId } : null;
};

const showApiKeyQuotaModal = async (host: ApiKeysManagerHost, key: ApiKey, summary: ApiKeyQuotaEditorData): Promise<boolean> => {
    const presenter = requireModalPresenter();
    const userAssignment = await fetchUserAssignment(host, summary);
    return await runModalSession<boolean>({
        owner: host.owner,
        presenter,
        modalId: MODAL_ID,
        onAlreadyOpen: 'error',
        initialResult: false,
        initialize: ({ modal, signal, setResult, close }) => {
            modal.dataset['keyId'] = summary.keyId;
            const resolver = createModalElementResolver(modal, 'Settings API key quota modal');
            const body = resolver.requireHTMLElement(`#${API_KEY_QUOTA_MODAL_BODY_CONTAINER_ID}`);
            const footer = resolver.requireHTMLElement(`#${API_KEY_QUOTA_MODAL_FOOTER_CONTAINER_ID}`);
            replaceChildrenFromTrustedHtml({ element: body, html: buildApiKeyQuotaModalBody(host, key, summary, MODAL_ID, userAssignment) });
            replaceChildrenFromTrustedHtml({ element: footer, html: buildApiKeyQuotaModalFooter(MODAL_ID) });
            const mode = requireSelectElement(resolver, selector('mode'), 'Quota mode', modal);
            const assignment = userAssignment ? requireSelectElement(resolver, selector('assigned-user'), 'Quota assigned user', modal) : null;
            const saveButton = requireButtonElement(resolver, selector('save'), 'Quota save', modal);
            const limits = resolver.requireHTMLElement(selector('limits'));
            const notice = resolver.requireHTMLElement(selector('save-notice'));
            const fields = QUOTA_LIMIT_FIELDS.map((token) => ({
                token,
                input: requireInputElement(resolver, selector(token), 'Quota limit', modal),
                error: resolver.requireHTMLElement(selector(`${token}-error`))
            }));
            const inputs = fields.map(({ input }) => input);
            const busy = createModalBusyState(modal, { controls: [mode, ...inputs, ...(assignment ? [assignment] : [])].map((element) => ({ element })) });
            const baseline = quotaLimitValues(summary.config);
            let assignedUserId = summary.assignedUserId;
            let maximum = summary.maxHourlyWindowHours;
            let uncertain = false;

            const readDraft = () => {
                const value = mode.value;
                const quotaMode: ApiKeyQuotaMode | null = value === 'none' || value === 'tokens' || value === 'requests' ? value : null;
                const selectedUserId = assignment ? (assignment.value === '' ? null : Number(assignment.value)) : assignedUserId;
                const values = { ...baseline };
                for (const { token, input } of fields) values[token] = readQuotaLimit(input);
                const quotaChanged = quotaMode !== summary.config.mode || (quotaMode !== 'none' && fields.some(({ token }) => values[token] !== baseline[token]));
                const issues = quotaMode && quotaChanged ? validateQuotaDraft(quotaMode, values, maximum) : new Map<QuotaLimitField, QuotaFieldError>();
                const validAssignment = selectedUserId === null || (Number.isSafeInteger(selectedUserId) && selectedUserId > 0);
                return { quotaMode, selectedUserId, values, quotaChanged, issues, valid: quotaMode !== null && issues.size === 0 && validAssignment && !uncertain, assignmentChanged: selectedUserId !== assignedUserId };
            };
            const changeSurfaces = new FieldStateTracker({
                getElement: (token) => (token === 'mode' ? mode : token === 'assigned-user' ? assignment : (fields.find((field) => field.token === token)?.input ?? null))
            });
            const sync = (): void => {
                const draft = readDraft();
                changeSurfaces.setModified('mode', draft.quotaMode !== summary.config.mode);
                changeSurfaces.setModified('assigned-user', draft.assignmentChanged);
                for (const { token, input, error } of fields) {
                    const issue = draft.issues.get(token);
                    const message = issue ? quotaError(issue, maximum) : null;
                    changeSurfaces.setModified(token, draft.quotaMode !== 'none' && draft.values[token] !== baseline[token]);
                    changeSurfaces.setInvalid(token, message);
                    setFieldErrorMessage(input, error, message);
                }
            };
            const applyMode = (): void => {
                const unlimited = mode.value === 'none';
                setPresenceHidden(limits, unlimited, { animate: false });
                setControlDisabledStateForEach(inputs, unlimited);
                sync();
            };

            const save = createSaveController({
                owner: host.owner,
                isCurrent: () => !signal.aborted,
                headerContextId: `${MODAL_ID}:${summary.keyId}`,
                headerPriority: SAVE_HEADER_PRIORITY_MODAL,
                requestContextLabel: 'API key quota save',
                units: [
                    {
                        id: 'api-key-quota',
                        hasChanges: () => {
                            const draft = readDraft();
                            return draft.quotaChanged || draft.assignmentChanged;
                        },
                        isValid: () => readDraft().valid,
                        save: async () => {
                            const draft = readDraft();
                            if (!draft.valid || draft.quotaMode === null) return { type: 'stop' };
                            const payload = draft.quotaChanged ? buildQuotaUpdatePayload(draft.quotaMode, draft.values) : null;
                            let assignmentSaved = false;
                            try {
                                if (draft.assignmentChanged) {
                                    if (draft.selectedUserId === null) await host.api.unassignApiKeyFromUser(summary.keyId);
                                    else await host.api.assignApiKeyToUser(summary.keyId, draft.selectedUserId);
                                    assignedUserId = draft.selectedUserId;
                                    assignmentSaved = true;
                                    setResult(true);
                                }
                                if (signal.aborted) return { type: 'stop' };
                                if (payload) await host.api.updateApiKeyQuota(summary.keyId, payload);
                                setResult(true);
                                return undefined;
                            } catch (error) {
                                if (signal.aborted) return { type: 'stop' };
                                const status = error instanceof APIError ? error.status : null;
                                uncertain = status === null || status === 408 || status >= 500;
                                if (uncertain) setResult(true);
                                const nextMaximum = readApiErrorDetail(error, 'maximum');
                                if (readApiErrorDetail(error, 'reason') === 'hourly_window_exceeds_maximum' && isNonNegativeInteger(nextMaximum)) {
                                    maximum = nextMaximum;
                                } else if (!uncertain && !assignmentSaved) {
                                    host.notifications.feedback.handle(ensureError(error), 'API key quota save');
                                }
                                if (uncertain || assignmentSaved) {
                                    notice.textContent = uncertain ? i18n.t('settings.apiKeys.quota.errors.saveUnconfirmed') : i18n.t('settings.apiKeys.quota.errors.assignmentSaved');
                                    setPresenceHidden(notice, false);
                                }
                                return { type: 'stop' };
                            }
                        }
                    }
                ],
                onSaveComplete: () => {
                    host.notifications.feedback.show(i18n.t('settings.apiKeys.quota.notifications.updateSuccess'), 'success');
                    close('confirm');
                }
            });
            const detachPending = attachPendingOperationCloseGuard({ modal, presenter, isPending: save.isSaving });
            applyMode();
            modal.addEventListener('input', sync, { signal });
            modal.addEventListener('change', sync, { signal });
            mode.addEventListener('change', applyMode, { signal });
            save.attach({
                resolveSaveButtons: () => [saveButton],
                onBusyChange: (saving) => {
                    busy.setBusy(saving);
                    if (!saving) applyMode();
                },
                busyRoots: [modal],
                autoNotifyRoot: modal
            });
            applyProgressWidths(modal, (element, property, value) => host.view.pageDom.updateStyle(element, property, value));

            return {
                dispose: () => {
                    detachPending();
                    save.dispose();
                    busy.setBusy(false);
                    changeSurfaces.clearAll();
                    body.textContent = '';
                    footer.textContent = '';
                    delete modal.dataset['keyId'];
                }
            };
        }
    });
};

export { settingsApiKeyQuotaModalDefinition, showApiKeyQuotaModal };
