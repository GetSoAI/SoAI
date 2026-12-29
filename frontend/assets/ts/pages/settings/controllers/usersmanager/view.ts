/* SoAI - Settings page users manager rendering [frontend/assets/ts/pages/settings/controllers/usersmanager/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { LOGOUT_ICON } from '@core/headeractions/constants.ts';
import { renderSettingsRecordActions } from '@core/settings/recordActions.ts';
import { createSearchTextIndex } from '@core/search/searchQuery.ts';
import { i18n } from '@core/i18n/index.ts';
import { toTrustedUiHtml } from '@core/security/public.ts';
import { escapeAttribute } from '@core/security/textSanitizer.ts';
import { renderSection, renderSettingsRecordList, renderSettingsSubgroup } from '@core/settings/settingsMarkup.ts';
import { renderSettingsTitlebarAddButton, renderSettingsTitlebarRefreshButton } from '@core/settings/titlebarActions.ts';
import type { WebuiUser } from '@core/api/contracts/webuiUserContracts.ts';
import { buildFilterMarkup } from '@core/routing/pages/basepagelayout/view.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { renderEmptyState } from '@core/ui/emptyState.ts';
import { renderSettingsCapabilityNotice, type SettingsCapabilityAvailability } from '@features/settings/public.ts';

import { type UsersActionId, USERS_ACTION_ADD_USER, USERS_ACTION_CHANGE_PASSWORD, USERS_ACTION_CHANGE_WORKSPACE_PATH, USERS_ACTION_DELETE_USER, USERS_ACTION_LOGOUT_USER, USERS_ACTION_REFRESH, USERS_ACTION_RENAME, USERS_ACTION_SELECT_ROLE } from '@pages/settings/controllers/usersmanager/constants.ts';
import { renderSessionsContent } from '@pages/settings/controllers/usersmanager/WebuiSessions.ts';

interface UsersManagerRenderContext {
    availability: SettingsCapabilityAvailability;
    canAdministerUsers: boolean;
    productSection: string;
}

const buildRoleBadgeClass = (isAdmin: boolean): string => (isAdmin ? 'settings-record-badge--warning' : 'settings-record-badge--active');

const buildUserRoleBadgeText = (isAdmin: boolean): string => {
    if (isAdmin) {
        return i18n.t('settings.users.roles.adminBadge');
    }
    return i18n.t('settings.users.roles.userBadge');
};

type UserItemContext = { user: WebuiUser; sanitizeHtml: (value: string) => string; isCurrentUser: (userId: string) => boolean; canChangePassword: (userId: string) => boolean; shouldDisableChangeRole: (userId: string) => boolean; shouldDisableDelete: (userId: string) => boolean; showAdminActions: boolean; showRoleChange: boolean };
const userPresentation = (context: UserItemContext) => {
    const { user, isCurrentUser, shouldDisableDelete } = context;
    const userId = String(user.id);
    const isAdmin = user.isAdmin;
    const isDefaultWorkspacePath = user.workspacePath === user.defaultWorkspacePath;
    const actions: { action: UsersActionId; label: string; icon: IconName; disabled: boolean }[] = [];
    const addCommand = (action: UsersActionId, label: string, icon: IconName, disabled = false): void => {
        actions.push({ action, label, icon, disabled });
    };
    if (context.showAdminActions) addCommand(USERS_ACTION_CHANGE_WORKSPACE_PATH, i18n.t('settings.users.changeWorkspacePath'), 'folder');
    if (isCurrentUser(userId) || context.showAdminActions) addCommand(USERS_ACTION_RENAME, i18n.t('settings.users.rename.button'), 'rename');
    if (context.canChangePassword(userId)) addCommand(USERS_ACTION_CHANGE_PASSWORD, i18n.t('settings.users.passwordButton'), 'key');
    if (isCurrentUser(userId)) addCommand(USERS_ACTION_LOGOUT_USER, i18n.t('header.menu.logout'), LOGOUT_ICON);
    if (context.showAdminActions) addCommand(USERS_ACTION_DELETE_USER, i18n.t('settings.users.deleteButton'), 'delete', shouldDisableDelete(userId));
    const roleBadgeText = buildUserRoleBadgeText(isAdmin);
    const idLabel = i18n.t('settings.users.labels.idValue', { id: userId });
    const workspacePathLabel = i18n.t('settings.users.labels.workspacePathValue', {
        folder: user.workspacePathResolved,
        default: isDefaultWorkspacePath ? i18n.t('settings.users.labels.defaultSuffix') : ''
    });

    return { actions, idLabel, roleBadgeText, workspacePathLabel, role: context.showRoleChange ? { label: i18n.t('settings.users.roleButton'), admin: i18n.t('settings.users.roleOptions.admin'), user: i18n.t('settings.users.roleOptions.user') } : null };
};
const createUserSearchIndex = (context: UserItemContext): string => {
    const presentation = userPresentation(context);
    return createSearchTextIndex([context.user.username, presentation.idLabel, presentation.roleBadgeText, presentation.workspacePathLabel, presentation.role?.label ?? '', presentation.role?.admin ?? '', presentation.role?.user ?? '', ...presentation.actions.map((command) => command.label)]);
};
const buildUserItem = (context: UserItemContext): string => {
    const presentation = userPresentation(context);
    const { idLabel, roleBadgeText, workspacePathLabel, role } = presentation;
    const { user, sanitizeHtml, shouldDisableChangeRole, shouldDisableDelete } = context;
    const isAdmin = user.isAdmin;
    const userId = String(user.id);
    const userIdAttr = escapeAttribute(userId);
    const sanitizedUsername = sanitizeHtml(user.username);

    const roleControl = role
        ? buildFilterMarkup({
              type: 'select',
              id: `settings-user-role-${userId}`,
              selectionPrefix: role.label,
              attributes: { 'aria-label': role.label, 'data-action': USERS_ACTION_SELECT_ROLE, 'data-user-id': userId, 'data-command-menu-icon': 'user', 'data-page-actions-menu-close-on-change': 'true', disabled: shouldDisableDelete(userId) },
              options: [
                  { value: 'admin', label: role.admin, selected: isAdmin, disabled: isAdmin },
                  { value: 'user', label: role.user, selected: !isAdmin, disabled: !isAdmin || shouldDisableChangeRole(userId) }
              ]
          })
        : undefined;
    const actions = renderSettingsRecordActions(
        presentation.actions.map((command) => {
            const deleting = command.action === USERS_ACTION_DELETE_USER;
            return { ...command, variant: deleting ? 'ui-variant-danger' : 'ui-variant-neutral', disabledLabel: deleting ? i18n.t('settings.users.lastUserWarning') : command.label, attributes: { 'data-user-id': userId, 'data-username': deleting ? user.username : null } };
        }),
        roleControl
    ).html;
    const roleBadgeClass = buildRoleBadgeClass(isAdmin);
    return `<div class="settings-record-item settings-record-item--user" data-user-id="${userIdAttr}"><div class="settings-record-info"><div class="settings-record-header"><span class="settings-record-label">${sanitizedUsername}</span><span class="settings-record-id-label">${sanitizeHtml(idLabel)}</span><span class="settings-record-badge user-role-badge ${roleBadgeClass}">${roleBadgeText}</span></div><div class="settings-record-meta"><span>${sanitizeHtml(workspacePathLabel)}</span></div></div>${actions}</div>`;
};

const renderUsersSection = (context: UsersManagerRenderContext): string => {
    const addUserLabel = i18n.t('settings.users.addUserButton');
    const addUserBtn = context.canAdministerUsers ? renderSettingsTitlebarAddButton({ id: 'add-user-btn', action: USERS_ACTION_ADD_USER, label: addUserLabel }) : '';
    const refreshBtn = renderSettingsTitlebarRefreshButton({ id: 'users-refresh-btn', action: USERS_ACTION_REFRESH, label: i18n.t('settings.users.refreshButton') });
    return renderSection({
        title: i18n.t('settings.users.sectionTitle'),
        description: i18n.t('settings.users.sectionDescription'),
        className: 'settings-section--users',
        trailing: `${refreshBtn}${addUserBtn}`,
        content: `<div class="settings-record-status" id="users-notice">${renderSettingsCapabilityNotice(context.availability)}</div>${renderSettingsSubgroup({
            title: i18n.t('settings.users.list.title'),
            description: i18n.t('settings.users.list.description'),
            content: renderSettingsRecordList({
                id: 'users-list',
                empty: '',
                items: ['<div class="settings-record-rows"></div><div class="settings-record-status" id="users-empty"></div>'],
                className: 'settings-record-list--users settings-record-list--bounded'
            })
        })}${renderSettingsSubgroup({
            title: i18n.t('settings.users.sessions.title'),
            description: i18n.t('settings.users.sessions.description'),
            attributes: { id: 'webui-sessions-subgroup' },
            content: renderSettingsRecordList({ id: 'webui-sessions-list', items: [], empty: renderSessionsContent(true).html, className: 'settings-record-list--sessions' })
        })}${context.productSection}`
    });
};

const renderUserEmpty = (empty: boolean) => toTrustedUiHtml(empty ? renderEmptyState({ title: i18n.t('settings.users.list.empty'), className: 'ui-empty-state--simple' }).html : '');
export type { UserItemContext };
export { createUserSearchIndex, renderUsersSection, buildUserItem, renderUserEmpty };
