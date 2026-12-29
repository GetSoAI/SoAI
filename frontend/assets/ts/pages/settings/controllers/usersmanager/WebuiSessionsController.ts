/* SoAI - Settings page WebUI sessions controller [frontend/assets/ts/pages/settings/controllers/usersmanager/WebuiSessionsController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { WebuiSession } from '@core/api/contracts/webuiSessionContracts.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { toTrustedUiHtml } from '@core/security/public.ts';
import { createSettingsCapabilityAvailability, markSettingsCapabilityFailed, markSettingsCapabilityReady, renderSettingsCapabilityNotice } from '@features/settings/public.ts';
import { RecordWindow, indexRecords } from '@pages/settings/controllers/usersmanager/recordWindowController.ts';
import { recordLocale } from '@pages/settings/controllers/usersmanager/recordSearchState.ts';
import { createAbortError, isAbortError, throwIfAborted } from '@core/errors/abort.ts';
import { requireTrimmedDataAttribute } from '@core/dom/attributes.ts';
import { bindDataActionListener } from '@core/dom/dataActionBinding.ts';
import { narrowButton } from '@core/dom/narrowElement.ts';
import { i18n } from '@core/i18n/index.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { runDetachedWithBoundary } from '@pages/settings/controllers/page/detachedBoundaries.ts';
import { executeConfirmedButtonAction } from '@pages/settings/controllers/page/confirmedactionexecution/service.ts';
import type { UsersManagerHost } from '@pages/settings/controllers/usersmanager/types.ts';
import { sessionIdentifier, renderSessionItem, isSessionsActionId, renderSessionStatus, SESSIONS_ACTION_REVOKE_ALL } from '@pages/settings/controllers/usersmanager/WebuiSessions.ts';

class WebuiSessionsController {
    readonly #host: UsersManagerHost;
    readonly #onSnapshot: () => void;
    #abortController: AbortController | null = null;
    readonly #reads = new LatestRequestController();
    #mutationInFlight = false;
    #availability = createSettingsCapabilityAvailability();
    #records: RecordWindow<WebuiSession> | null = null;
    #snapshot = indexRecords<WebuiSession>([], (session) => session.jti);

    get snapshot() {
        return this.#snapshot;
    }

    constructor(host: UsersManagerHost, onSnapshot: () => void) {
        this.#onSnapshot = onSnapshot;
        this.#host = host;
    }

    mount(container: HTMLElement): void {
        this.destroy();
        try {
            const abortController = new AbortController();
            this.#abortController = abortController;
            const subgroup = this.#host.view.pageDom.requireHTMLElement('webui-sessions-subgroup', container);
            const list = this.#host.view.pageDom.requireHTMLElement('webui-sessions-list', subgroup);
            this.#records = new RecordWindow<WebuiSession>(
                list,
                'data-session-id',
                (left, right) => left.deviceLabel === right.deviceLabel && left.clientType === right.clientType && left.userAgent === right.userAgent && left.lastSeenAtMs === right.lastSeenAtMs && left.createdAtMs === right.createdAtMs && left.current === right.current,
                (error) => this.#failed(error)
            );
            const revokeAllButton = narrowButton(this.#host.view.pageDom.requireHTMLElement('webui-sessions-revoke-all-btn', subgroup), 'Revoke all sessions button');
            if (requireTrimmedDataAttribute(revokeAllButton, 'action', 'Revoke all sessions button') !== SESSIONS_ACTION_REVOKE_ALL) {
                throw new Error('Revoke all sessions button is missing required data-action');
            }
            bindDataActionListener({
                root: subgroup,
                eventType: 'click',
                signal: abortController.signal,
                isAction: isSessionsActionId,
                preventDefault: 'always',
                mouseButton: 'primary',
                ignoreDisabled: true,
                onAction: async ({ action, actionElement }): Promise<void> => {
                    await this.#host.execution.runWithBoundary('settings:webuiSessions', () => this.#revoke(narrowButton(actionElement, 'Session revoke button'), action === SESSIONS_ACTION_REVOKE_ALL, abortController.signal));
                }
            });
            runDetachedWithBoundary(this.#host.execution, 'settings:refreshSessions', () => this.refresh());
        } catch (error) {
            this.destroy();
            throw error;
        }
    }

    async refresh(): Promise<boolean> {
        if (!this.#abortController) return false;
        return (
            (await this.#reads.runLatest(async (run) => {
                try {
                    const sessions = await this.#host.api.listSessions({ signal: run.signal });
                    if (run.isStale()) return false;
                    this.#snapshot = indexRecords(sessions, (session) => {
                        if (sessionIdentifier(session) !== session.jti) throw new Error('Invalid session identifier');
                        return session.jti;
                    });
                    this.#availability = markSettingsCapabilityReady();
                    this.#status();
                    this.#onSnapshot();
                    return true;
                } catch (error) {
                    if (run.isCurrent() && !isAbortError(error)) this.#failed(ensureError(error));
                    return false;
                }
            })) ?? false
        );
    }

    #failed(error: Error): void {
        this.#availability = markSettingsCapabilityFailed(this.#availability);
        this.#status();
        errorHandler.warn('WebuiSessionsController', 'Active session refresh failed', error);
        this.#host.notifications.feedback.show(i18n.t('settings.users.sessions.loadFailed'), 'error');
    }

    #status(): void {
        const dom = this.#host.view.pageDom;
        const status = dom.requireHTMLElement('sessions-status');
        const ready = this.#availability.status === 'ready';
        dom.updateHtml(status, ready ? renderSessionStatus(false, !this.#snapshot.ids.length) : toTrustedUiHtml(renderSettingsCapabilityNotice(this.#availability)));
        if (!this.#mutationInFlight) setControlDisabledState(narrowButton(dom.requireHTMLElement('webui-sessions-revoke-all-btn'), 'Revoke all sessions button'), this.#availability.updatedAtMs === null);
    }

    cancelBuild(): void {
        this.#records?.cancelBuild();
    }

    present(query: string, ids: readonly string[], active: boolean): void {
        this.#records?.present({ ids, lookup: this.#snapshot.lookup, query, render: renderSessionItem, locale: recordLocale(), policy: '' }, active);
    }

    destroy(): void {
        this.#reads.invalidate();
        this.#abortController?.abort('webui-sessions-destroy');
        this.#abortController = null;
        this.#records?.dispose();
        this.#records = null;
        this.#availability = createSettingsCapabilityAvailability();
        this.#snapshot = indexRecords<WebuiSession>([], (session) => session.jti);
    }

    async #revoke(button: HTMLButtonElement, all: boolean, signal: AbortSignal): Promise<void> {
        if (signal.aborted || this.#mutationInFlight) return;
        const identifier = all ? null : requireTrimmedDataAttribute(button, 'jti', 'Session revoke button');
        const current = all ? null : requireTrimmedDataAttribute(button, 'current', 'Session revoke button');
        if (current !== null && current !== 'true' && current !== 'false') throw new Error('Session revoke button has invalid current-session state');
        if (identifier !== null && button.closest('[data-collection-id]')?.getAttribute('data-collection-id') !== identifier) throw new Error('Session button does not match the mounted session');
        const api = this.#host.api;
        const epoch = api.getAuthEpoch();
        const endsSession = all || current === 'true';
        this.#mutationInFlight = true;
        try {
            await executeConfirmedButtonAction({
                host: this.#host.execution,
                button,
                boundaryName: all ? 'settings:revokeAllWebuiSessions' : 'settings:revokeWebuiSession',
                confirmOptions: {
                    title: all ? i18n.t('settings.users.sessions.revokeAll.confirmTitle') : i18n.t('settings.users.sessions.confirm.title'),
                    message: all ? i18n.t('settings.users.sessions.revokeAll.confirmMessage') : i18n.t('settings.users.sessions.confirm.message'),
                    confirmText: all ? i18n.t('settings.users.sessions.revokeAll.button') : i18n.t('settings.users.sessions.revoke'),
                    cancelText: i18n.t('common.cancel'),
                    variant: 'danger'
                },
                action: async () => {
                    throwIfAborted(signal);
                    if (api.getAuthEpoch() !== epoch) throw createAbortError('Authentication changed during session confirmation');
                    if (identifier !== null && this.#snapshot.lookup.get(identifier)?.current !== (current === 'true')) throw new Error('Session changed before confirmation');
                    const result = await (identifier === null ? api.revokeAllSessions() : api.revokeSession(identifier));
                    if (endsSession && api.getAuthEpoch() === epoch) {
                        this.#reads.invalidate();
                        await api.invalidateSession();
                    }
                    return result;
                },
                successMessage: all ? null : i18n.t('settings.users.sessions.revoked'),
                afterSuccess: async (): Promise<void> => {
                    if (!endsSession && !signal.aborted && api.getAuthEpoch() === epoch) await this.refresh();
                }
            });
        } finally {
            this.#mutationInFlight = false;
        }
    }
}

export { WebuiSessionsController };
