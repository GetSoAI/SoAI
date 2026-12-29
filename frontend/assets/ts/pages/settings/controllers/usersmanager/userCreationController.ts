/* SoAI - Administrator human-user creation controller [frontend/assets/ts/pages/settings/controllers/usersmanager/userCreationController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { publishTerminalAccessPolicyInvalidation } from '@core/routing/router/terminalAccessPolicy.ts';
import { dom } from '@core/dom/dom.ts';
import { createElementResolver } from '@core/dom/elementResolver.ts';
import { requireInputElement } from '@core/dom/typedElements.ts';
import { uiHtml, uiText } from '@core/security/uiHtml.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH } from '@core/users/password.ts';
import { isCanonicalUsernameInput, requireCanonicalUsername } from '@core/users/username.ts';
import type { UsersManagerActionContext } from '@pages/settings/controllers/usersmanager/types.ts';

const validateNewUserPassword = (password: string): string | null => {
    if (password.length < PASSWORD_MIN_LENGTH) return i18n.t('settings.users.passwordModal.validation.tooShort');
    if (password.length > PASSWORD_MAX_LENGTH) return i18n.t('settings.users.passwordModal.validation.tooLong');
    return null;
};

const createAdministratorField = (): { element: HTMLElement; isAdministrator: () => boolean } => {
    const element = dom.create('fieldset', { className: 'confirmation-fields' });
    dom.setHTML(element, uiHtml`<label class="toggle-switch"><input type="checkbox" id="settings-new-user-administrator"><span class="slider"></span><span>${uiText(i18n.t('settings.users.addUserModal.yesAdmin'))}</span></label>`, { escape: false });
    const input = requireInputElement(createElementResolver(element, 'New user role'), '#settings-new-user-administrator', 'New user administrator role');
    return { element, isAdministrator: () => input.checked };
};

const performAddUserAction = async ({ host, reloadUsers }: UsersManagerActionContext): Promise<void> => {
    await host.execution.runWithBoundary('settings:showAddUserModal', async () => {
        const rawUsername = await requireDialogsService().showPrompt({
            owner: host.owner,
            title: i18n.t('settings.users.addUserModal.title'),
            message: i18n.t('settings.users.addUserModal.usernamePrompt'),
            defaultValue: '',
            inputType: 'text',
            autocomplete: 'username',
            validate: (value) => (isCanonicalUsernameInput(value) ? null : i18n.t('settings.users.addUserModal.invalidUsername'))
        });
        if (rawUsername === null) return;
        const username = requireCanonicalUsername(rawUsername);
        const password = await requireDialogsService().showPrompt({
            owner: host.owner,
            title: i18n.t('settings.users.addUserModal.title'),
            message: i18n.t('settings.users.addUserModal.passwordPrompt'),
            defaultValue: '',
            inputType: 'password',
            autocomplete: 'new-password',
            validate: validateNewUserPassword
        });
        if (password === null) return;
        const role = createAdministratorField();
        const confirmed = await requireDialogsService().showConfirmation({
            owner: host.owner,
            title: i18n.t('settings.users.addUserModal.roleTitle'),
            message: i18n.t('settings.users.addUserModal.roleMessage', { username }),
            fields: role.element,
            confirmText: i18n.t('settings.users.addUserModal.title'),
            cancelText: i18n.t('common.cancel'),
            variant: 'info'
        });
        if (!confirmed) return;
        const isAdmin = role.isAdministrator();
        await host.execution.confirmAndExecute(
            'settings:createUser',
            null,
            async () => {
                if (!host.state.canAdministerUsers()) throw new Error('User creation no longer permitted');
                await host.execution.runPageTask('settings.createUser', () => host.api.createUser(username, password, isAdmin), {
                    displayName: i18n.t('settings.users.addUserModal.title')
                });
                publishTerminalAccessPolicyInvalidation();
                await reloadUsers();
                return null;
            },
            i18n.t('settings.notifications.userCreateSuccess'),
            null,
            null
        );
    });
};

export { performAddUserAction };
