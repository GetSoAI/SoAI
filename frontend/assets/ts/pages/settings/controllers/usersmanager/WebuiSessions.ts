/* SoAI - Settings page control layer users manager WebUI sessions [frontend/assets/ts/pages/settings/controllers/usersmanager/WebuiSessions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { LOGOUT_ICON } from '@core/headeractions/constants.ts';
import { renderSettingsRecordActions } from '@core/settings/recordActions.ts';
import type { WebuiSession } from '@core/api/contracts/webuiSessionContracts.ts';
import { createActionIdSet } from '@core/dom/actions/actionIdGuard.ts';
import { i18n } from '@core/i18n/index.ts';
import { createSearchTextIndex } from '@core/search/searchQuery.ts';
import { formatDateTime } from '@core/primitives/dateTime.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { escapeHtml, sanitizeText } from '@core/security/textSanitizer.ts';
import { renderEmptyState } from '@core/ui/emptyState.ts';

const SESSIONS_ACTION_REVOKE = 'settings-sessions-revoke';
const SESSIONS_ACTION_REVOKE_ALL = 'settings-sessions-revoke-all';

type SessionsActionId = typeof SESSIONS_ACTION_REVOKE | typeof SESSIONS_ACTION_REVOKE_ALL;

const { guard: isSessionsActionId } = createActionIdSet<SessionsActionId>(SESSIONS_ACTION_REVOKE, SESSIONS_ACTION_REVOKE_ALL);

const renderRevokeAllItem = (loading: boolean): TrustedHtml => {
    const title = i18n.t('settings.users.sessions.revokeAll.title');
    const description = i18n.t('settings.users.sessions.revokeAll.description');
    const buttonLabel = i18n.t('settings.users.sessions.revokeAll.button');
    return toTrustedUiHtml(`<div id="webui-sessions-revoke-all-item" class="settings-record-item settings-record-item--session"><div class="settings-record-info"><div class="settings-record-header"><span class="settings-record-label">${escapeHtml(title)}</span></div><div class="settings-record-meta"><span>${escapeHtml(description)}</span></div></div>${renderSettingsRecordActions([{ action: SESSIONS_ACTION_REVOKE_ALL, label: buttonLabel, icon: 'close', variant: 'ui-variant-danger', disabled: loading, attributes: { id: 'webui-sessions-revoke-all-btn' } }]).html}</div>`);
};

const resolveSessionPresentation = (session: WebuiSession) => ({
    label: session.deviceLabel,
    clientType: session.clientType === 'android' ? i18n.t('settings.users.sessions.clientTypes.android') : i18n.t('settings.users.sessions.clientTypes.web'),
    currentLabel: session.current ? i18n.t('settings.users.sessions.current') : '',
    userAgent: session.userAgent || i18n.t('common.notAvailable'),
    lastSeen: i18n.t('settings.users.sessions.lastSeen', { value: formatDateTime(session.lastSeenAtMs, false) }),
    created: i18n.t('settings.users.sessions.created', { value: formatDateTime(session.createdAtMs, false) }),
    revokeLabel: session.current ? i18n.t('header.menu.logout') : i18n.t('settings.users.sessions.revoke')
});

const createSessionSearchIndex = (session: WebuiSession): string => {
    const presentation = resolveSessionPresentation(session);
    const metadata = presentation.clientType + presentation.lastSeen + presentation.created + presentation.userAgent;
    return createSearchTextIndex([presentation.label, metadata, presentation.label + presentation.currentLabel + metadata + presentation.revokeLabel]);
};

const sessionIdentifier = (session: WebuiSession) => sanitizeText(session.jti, { trim: false }).trim();

const renderSessionItem = (session: WebuiSession): TrustedHtml => {
    const presentation = resolveSessionPresentation(session);
    const currentBadge = session.current ? uiHtml`<span class="settings-record-badge settings-record-badge--active">${presentation.currentLabel}</span>` : EMPTY_UI_HTML;
    const sessionId = sessionIdentifier(session);
    return uiHtml`<div class="settings-record-item settings-record-item--session" data-session-id="${uiAttr(sessionId)}"><div class="settings-record-info"><div class="settings-record-header"><span class="settings-record-label">${presentation.label}</span>${currentBadge}</div><div class="settings-record-meta"><span>${presentation.clientType}</span><span>${presentation.lastSeen}</span><span>${presentation.created}</span><span>${presentation.userAgent}</span></div></div>${renderSettingsRecordActions([{ action: SESSIONS_ACTION_REVOKE, label: presentation.revokeLabel, icon: session.current ? LOGOUT_ICON : 'close', variant: session.current ? 'ui-variant-neutral' : 'ui-variant-danger', attributes: { 'data-jti': sessionId, 'data-current': String(session.current) } }])}</div>`;
};

const renderSessionStatus = (loading: boolean, empty: boolean): TrustedHtml => (loading || empty ? renderEmptyState({ title: loading ? i18n.t('common.loading') : i18n.t('settings.users.sessions.empty'), loading, className: 'ui-empty-state--simple' }) : EMPTY_UI_HTML);
const renderSessionsContent = (loading: boolean): TrustedHtml => uiHtml`${renderRevokeAllItem(loading)}<div class="settings-record-rows"></div><div class="settings-record-status" id="sessions-status">${renderSessionStatus(loading, !loading)}</div>`;

export { sessionIdentifier, renderSessionItem, renderSessionStatus, createSessionSearchIndex, isSessionsActionId, renderSessionsContent, SESSIONS_ACTION_REVOKE, SESSIONS_ACTION_REVOKE_ALL };
export type { SessionsActionId };
