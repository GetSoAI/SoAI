/* SoAI - Settings page users manager [frontend/assets/ts/pages/settings/controllers/UsersManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { requireTrimmedDataAttribute } from '@core/dom/attributes.ts';
import { bindDataActionListener } from '@core/dom/dataActionBinding.ts';
import { getSelectDefaultValue } from '@core/dom/selectSelection.ts';
import { narrowButton, narrowSelect } from '@core/dom/narrowElement.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { WebuiUser } from '@core/api/contracts/webuiUserContracts.ts';
import { RecordWindow } from '@pages/settings/controllers/usersmanager/recordWindowController.ts';
import { RecordSearch, recordLocale } from '@pages/settings/controllers/usersmanager/recordSearchState.ts';
import { runDetachedWithBoundary } from '@pages/settings/controllers/page/detachedBoundaries.ts';
import { getWindow } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { settleSettingsCapability, renderSettingsCapabilityNotice, markSettingsCapabilityRefreshing, markSettingsCapabilityFailed, markSettingsCapabilityReady, SettingsSectionLifecycle } from '@features/settings/public.ts';

import { USERS_ACTION_ADD_USER, isUsersRoleSelectActionId } from '@pages/settings/controllers/usersmanager/constants.ts';
import { performChangeUserRoleAction } from '@pages/settings/controllers/usersmanager/controller.ts';
import { executeUsersManagerAction, isUsersActionId, type UsersManagerClickContext } from '@pages/settings/controllers/usersmanager/events.ts';
import { createUserSnapshot, reconcileMembership, isCurrentUser, mergeUserMutationResult, shouldPreventAdminDemotion, shouldPreventUserDeletion } from '@pages/settings/controllers/usersmanager/state.ts';
import type { UsersManagerDependencies, UsersManagerHost } from '@pages/settings/controllers/usersmanager/types.ts';
import { createUserSearchIndex, type UserItemContext, buildUserItem, renderUserEmpty, renderUsersSection } from '@pages/settings/controllers/usersmanager/view.ts';
import { WebuiSessionsController } from '@pages/settings/controllers/usersmanager/WebuiSessionsController.ts';
import type { SettingsUsersContribution, SettingsUsersController } from '@core/edition/settingsContribution.ts';

class UsersManager {
    readonly #host: UsersManagerHost;
    readonly #lifecycle: SettingsSectionLifecycle = new SettingsSectionLifecycle();
    readonly #productContribution: SettingsUsersContribution | null;
    #productController: SettingsUsersController | null = null;
    readonly #sessionsController: WebuiSessionsController;

    #records: RecordWindow<WebuiUser> | null = null;
    #active = false;
    readonly #search = new RecordSearch();
    readonly #busyUsers = new Set<string>();
    #query = '';
    constructor({ host, productContribution }: UsersManagerDependencies) {
        if (!host) {
            throw new Error('UsersManager requires a host');
        }
        this.#host = host;
        this.#productContribution = productContribution;
        this.#sessionsController = new WebuiSessionsController(host, () => this.#present());
    }

    render(): TrustedHtml {
        return toTrustedUiHtml(
            renderUsersSection({
                availability: this.#host.state.getUsersAvailability(),
                canAdministerUsers: this.#host.state.canAdministerUsers(),
                productSection:
                    this.#productContribution?.render({
                        users: this.#host.state.getUsers(),
                        availability: this.#host.state.getUsersAvailability(),
                        sanitizeHtml: this.#host.view.sanitizeHtml
                    }) ?? ''
            })
        );
    }

    setupEventListeners(): void {
        this.dispose();
        this.#lifecycle.mount();
        try {
            const container = this.#host.view.pageDom.requireHTMLElement('users-content');
            const actionsSignal = this.#lifecycle.createAbortSignal('users-actions-dispose');
            const context: UsersManagerClickContext = {
                host: this.#host,
                reloadUsers: async () => {
                    await this.reload();
                },
                refresh: () => this.reload(true),
                getUserById: (userId) => this.getUserById(userId),
                isCurrentUser: (user) => this.isCurrentUser(user),
                applyUserResult: (user) => this.applyUserResult(user),
                signal: actionsSignal,
                shouldPreventAdminDemotion: (userId) => this.shouldPreventAdminDemotion(userId),
                shouldPreventUserDeletion: (userId) => this.shouldPreventUserDeletion(userId)
            };
            const shouldSkipClick = (event: Event): boolean => event.defaultPrevented;
            if (this.#productContribution !== null) {
                bindDataActionListener({
                    root: container,
                    eventType: 'click',
                    signal: actionsSignal,
                    isAction: this.#productContribution.isAction,
                    preventDefault: 'always',
                    mouseButton: 'primary',
                    ignoreDisabled: true,
                    beforeEvent: shouldSkipClick,
                    onAction: async ({ action }): Promise<void> => {
                        await this.#host.execution.runWithBoundary('settings:usersClick', async () => {
                            if (this.#productController === null) {
                                throw new Error('Trusted host user controller is not initialized');
                            }
                            await this.#productController.execute(action);
                        });
                    }
                });
            }
            bindDataActionListener({
                root: container,
                eventType: 'click',
                signal: actionsSignal,
                isAction: isUsersActionId,
                preventDefault: 'always',
                mouseButton: 'primary',
                ignoreDisabled: true,
                beforeEvent: shouldSkipClick,
                onAction: async ({ action, actionElement }): Promise<void> => {
                    await this.#host.execution.runWithBoundary('settings:usersClick', async () => {
                        await this.#runAction(actionElement, () => executeUsersManagerAction(action, actionElement, context));
                    });
                }
            });
            bindDataActionListener({
                root: container,
                eventType: 'change',
                signal: actionsSignal,
                isAction: isUsersRoleSelectActionId,
                preventDefault: 'never',
                ignoreDisabled: true,
                onAction: async ({ actionElement }): Promise<void> => {
                    await this.#host.execution.runWithBoundary('settings:usersRoleSelect', () => {
                        const select = narrowSelect(actionElement, 'Users role select');
                        const userId = requireTrimmedDataAttribute(select, 'user-id', 'Users role select');
                        const targetRole = select.value;
                        select.value = getSelectDefaultValue(select);
                        return this.#runAction(select, () => performChangeUserRoleAction({ ...context, userId, targetRole }));
                    });
                }
            });
            if (this.#host.state.canAdministerUsers()) {
                const addUserButton = narrowButton(this.#host.view.pageDom.requireHTMLElement('add-user-btn', container), 'Add user button');
                if (requireTrimmedDataAttribute(addUserButton, 'action', 'Add user button') !== USERS_ACTION_ADD_USER) {
                    throw new Error('Add user button is missing required data-action');
                }
            }

            this.#host.view.pageDom.requireHTMLElement('users-refresh-btn', container);
            const list = this.#host.view.pageDom.requireHTMLElement('users-list', container);
            this.#active = container.classList.contains('is-active');
            this.#records = new RecordWindow<WebuiUser>(
                list,
                'data-user-id',
                (left, right) => left.username === right.username && left.isAdmin === right.isAdmin && left.workspacePathResolved === right.workspacePathResolved && (left.workspacePath === left.defaultWorkspacePath) === (right.workspacePath === right.defaultWorkspacePath),
                (error) => {
                    errorHandler.warn('UsersManager', 'User presentation failed', error);
                    this.#host.state.setUsersAvailability(markSettingsCapabilityFailed(this.#host.state.getUsersAvailability()));
                    this.#status();
                }
            );
            this.#lifecycle.addCleanup(() => this.#search.dispose());
            this.#lifecycle.addCleanup(() => this.#records?.dispose());
            this.#lifecycle.addCleanup(() => this.#productController?.destroy());
            this.#lifecycle.addCleanup(() => this.#sessionsController.destroy());
            this.#productController = this.#productContribution?.createController(this.#host, container) ?? null;
            this.#productController?.syncUsers(this.#host.state.getUsers());
            this.#sessionsController.mount(container);
            this.#status();
            this.#present();
        } catch (error) {
            this.dispose();
            throw error;
        }
    }

    async #runAction(element: HTMLElement, execute: () => Promise<void>): Promise<void> {
        const identifier = element.dataset['userId'];
        if (!identifier) return execute();
        if (this.#busyUsers.has(identifier) || !this.getUserById(identifier) || element.closest('[data-collection-id]')?.getAttribute('data-collection-id') !== identifier) return;
        this.#busyUsers.add(identifier);
        try {
            await execute();
        } finally {
            this.#busyUsers.delete(identifier);
        }
    }

    setSectionActive(active: boolean): void {
        if (!this.#lifecycle.isMounted || this.#active === active) return;
        this.#active = active;
        this.#present();
    }

    #present(): void {
        const snapshot = this.#host.state.getSnapshot();
        const current = this.#host.state.getCurrentUserId();
        const admin = this.#host.state.canAdministerUsers();
        const context = (user: WebuiUser): UserItemContext => ({ user, sanitizeHtml: this.#host.view.sanitizeHtml, isCurrentUser: (identifier) => current === identifier, canChangePassword: (identifier) => admin || current === identifier, shouldDisableChangeRole: (identifier) => shouldPreventAdminDemotion(snapshot, identifier), shouldDisableDelete: (identifier) => shouldPreventUserDeletion(snapshot, identifier), showAdminActions: admin, showRoleChange: admin && snapshot.totalUsers > 1 });
        const policy = [current, admin, snapshot.totalUsers <= 1, snapshot.adminCount <= 1].join('|');
        const locale = recordLocale();
        const query = this.#query;
        const task = this.#search.update({ users: snapshot, sessions: this.#sessionsController.snapshot, query, locale, policy, index: (user) => createUserSearchIndex(context(user)) }, getWindow(), () => this.#host.filterSettings());
        if (task) {
            this.#records?.cancelBuild();
            this.#sessionsController.cancelBuild();
            runDetachedWithBoundary(this.#host.execution, 'settings:searchUsers', () => task);
        }
        const result = this.#search.result;
        if (this.#search.pending || !result) return;
        this.#records?.present({ ...snapshot, ids: result.userIds, query, locale, policy, render: (user) => toTrustedUiHtml(buildUserItem(context(user))) }, this.#active);
        this.#sessionsController.present(query, result.sessionIds, this.#active);
    }

    search(query: string): { pending: boolean; users: number; sessions: number } | null {
        if (!this.#lifecycle.isMounted) return null;
        this.#query = query;
        this.#present();
        return { pending: this.#search.pending, users: this.#search.result?.userIds.length ?? 0, sessions: this.#search.result?.sessionIds.length ?? 0 };
    }

    async reload(refreshAll = false): Promise<boolean> {
        const reloadRun = this.#lifecycle.beginReload('users-reload');
        if (reloadRun === null) return false;
        const dependent = refreshAll ? [settleSettingsCapability(this.#sessionsController.refresh()), settleSettingsCapability(this.refreshProductUsers())] : [];
        const previous = this.#host.state.getUsersAvailability();
        this.#host.state.setUsersAvailability(markSettingsCapabilityRefreshing(previous));
        this.#status();
        let refreshed = false;
        try {
            const incoming = await this.#host.api.listUsers({ signal: reloadRun.signal });
            if (!this.#lifecycle.isReloadCurrent(reloadRun)) return false;
            this.#accept(reconcileMembership(this.#host.state.getSnapshot(), incoming));
            this.#host.state.setUsersAvailability(markSettingsCapabilityReady());
            refreshed = true;
        } catch (error) {
            if (!this.#lifecycle.isReloadCurrent(reloadRun)) return false;
            this.#host.state.setUsersAvailability(markSettingsCapabilityFailed(previous));
            this.#host.notifications.feedback.handle(ensureError(error), 'Settings users load');
        }
        this.#renderUsersContent();
        const outcomes = await Promise.all(dependent);
        if (!this.#lifecycle.isReloadCurrent(reloadRun)) return false;
        for (const result of outcomes) if (!result.succeeded && result.error) this.#host.notifications.feedback.handle(result.error, 'Settings users refresh');
        return refreshed && outcomes.every((result) => result.succeeded && result.value);
    }

    async refreshProductUsers(): Promise<boolean> {
        const productController = this.#productController;
        if (!productController) {
            return true;
        }
        const refreshed = await productController.refresh();
        if (refreshed && this.#productController === productController) {
            this.#host.filterSettings();
            return true;
        }
        return false;
    }

    dispose(): void {
        try {
            this.#lifecycle.dispose('users-dispose');
        } finally {
            this.#query = '';
            this.#records = null;
            this.#productController = null;
        }
    }

    getUserById(userId: string): WebuiUser | null {
        return this.#host.state.getSnapshot().lookup.get(userId) ?? null;
    }

    isCurrentUser(user: WebuiUser): boolean {
        return isCurrentUser(this.#host.state.getCurrentUserId(), user);
    }

    applyUserResult(user: WebuiUser): void {
        if (!this.#lifecycle.isMounted || !this.getUserById(String(user.id))) return;
        const users = mergeUserMutationResult(this.#host.state.getUsers(), user);
        this.#accept(users);
        if (this.isCurrentUser(user)) runDetachedWithBoundary(this.#host.execution, 'settings:refreshSessions', () => this.#sessionsController.refresh());
        this.#renderUsersContent();
    }

    shouldPreventAdminDemotion(userId: string): boolean {
        return shouldPreventAdminDemotion(this.#host.state.getSnapshot(), userId);
    }

    shouldPreventUserDeletion(userId: string): boolean {
        return shouldPreventUserDeletion(this.#host.state.getSnapshot(), userId);
    }

    #accept(users: WebuiUser[]): void {
        const snapshot = createUserSnapshot(users);
        const previous = this.#host.state.getSnapshot();
        this.#host.state.setSnapshot(snapshot);
        if (this.#productController && (previous.totalUsers !== users.length || users.some((user, index) => previous.ids[index] !== String(user.id) || previous.lookup.get(String(user.id))?.username !== user.username))) this.#productController.syncUsers(users);
    }

    #status(): void {
        const dom = this.#host.view.pageDom;
        const availability = this.#host.state.getUsersAvailability();
        dom.updateHtml(dom.requireHTMLElement('users-notice'), toTrustedUiHtml(renderSettingsCapabilityNotice(availability)));
        dom.updateHtml(dom.requireHTMLElement('users-empty'), renderUserEmpty(!this.#host.state.getSnapshot().totalUsers && availability.status === 'ready'));
    }
    #renderUsersContent(): void {
        if (!this.#lifecycle.isMounted) return;
        this.#status();
        this.#present();
        this.#host.filterSettings();
    }
}

export { UsersManager };
