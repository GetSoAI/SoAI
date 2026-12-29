/* SoAI - Wizard page services effects [frontend/assets/ts/pages/wizard/services/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { WizardCompletionResult } from '@core/auth/public.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { isString } from '@core/typeGuards.ts';
import { beginLoadingButton, clearLoadingButtonIfNeeded } from '@core/ui/loadingbuttons/service.ts';
import { PASSWORD_MIN_LENGTH } from '@core/users/password.ts';
import { isCanonicalUsernameInput, USERNAME_MAX_LENGTH, USERNAME_MIN_LENGTH } from '@core/users/username.ts';
import { syncWizardSteps } from '@pages/wizard/contracts/constants.ts';
import { readWizardAccountFields, type WizardAccountFields } from '@pages/wizard/guards/validation.ts';
import type { WizardPageServiceHost } from '@pages/wizard/services/contracts.ts';
import type { WizardAccountUi } from '@pages/wizard/types.ts';

const isMessage = (value: string | null | undefined): value is string => isString(value) && value.trim().length > 0;

const isAccountCreated = (result: WizardCompletionResult): result is Extract<WizardCompletionResult, { status: 'authenticated' | 'sessionActivationFailed' }> => result.status === 'authenticated' || result.status === 'sessionActivationFailed';

const validateUsername = (username: string, isSubmit: boolean): string | null => {
    if (!isSubmit && username.length === 0) {
        return null;
    }
    if (username.length < USERNAME_MIN_LENGTH) {
        return i18n.t('wizard.userCreation.errors.usernameShort');
    }
    if (username.length > USERNAME_MAX_LENGTH || !isCanonicalUsernameInput(username)) {
        return i18n.t('wizard.userCreation.errors.usernameInvalid');
    }
    return null;
};

const validatePasswordLive = (password: string, confirmPassword: string): string | null => {
    const hasPassword = password.length > 0;
    const hasConfirm = confirmPassword.length > 0;
    if (!hasPassword && !hasConfirm) {
        return null;
    }
    if (hasPassword && password.length < PASSWORD_MIN_LENGTH) {
        return i18n.t('wizard.userCreation.errors.passwordShort');
    }
    if (hasPassword && hasConfirm && password !== confirmPassword) {
        return i18n.t('wizard.userCreation.errors.passwordMismatch');
    }
    return null;
};

const validatePasswordSubmit = (password: string, confirmPassword: string): string | null => {
    if (password.length < PASSWORD_MIN_LENGTH) {
        return i18n.t('wizard.userCreation.errors.passwordShort');
    }
    if (confirmPassword.length === 0 || password !== confirmPassword) {
        return i18n.t('wizard.userCreation.errors.passwordMismatch');
    }
    return null;
};

const resolveLiveValidationError = (fields: WizardAccountFields): string | null => validateUsername(fields.username, false) ?? validatePasswordLive(fields.password, fields.confirmPassword);

const resolveSubmitValidationError = (fields: WizardAccountFields): string | null => {
    const usernameError = validateUsername(fields.username, true);
    if (usernameError) {
        return usernameError;
    }
    const passwordError = validatePasswordSubmit(fields.password, fields.confirmPassword);
    if (passwordError) {
        return passwordError;
    }
    return null;
};

const resolveAccountCreationErrorText = (result: WizardCompletionResult): string => {
    const errorMessage = 'error' in result ? result.error : null;
    if (!isMessage(errorMessage)) {
        return i18n.t('wizard.userCreation.errors.generic');
    }
    return errorMessage;
};

const createWizardAccount = async (host: WizardPageServiceHost, account: WizardAccountUi, fields: WizardAccountFields, isCurrent: () => boolean): Promise<boolean> => {
    try {
        const result = await host.data.submitWizardAccount(fields.username, fields.password);
        if (!isCurrent()) return false;
        if (isAccountCreated(result) && result.user !== null) {
            host.view.state.adminUser = result.user;
            host.view.state.completedSummary = result.completion;
            host.view.state.isSessionActivationRequired = result.status === 'sessionActivationFailed';
            syncWizardSteps(host.view.state);
            host.data.markWizardHasUsers();
            if (result.status === 'sessionActivationFailed') host.completion.notify(i18n.t('wizard.notifications.accountCreatedSignInRequired'), 'warning');
            return true;
        }

        host.view.syncAccountError(account, resolveAccountCreationErrorText(result));
        return false;
    } catch (error) {
        if (!isCurrent()) return false;
        const runtimeError = ensureError(error);
        host.completion.logError('Failed to create admin user', runtimeError);
        host.view.syncAccountError(account, i18n.t('wizard.userCreation.errors.generic'));
        throw runtimeError;
    }
};

const handleWizardAccountSubmission = async (host: WizardPageServiceHost, account: WizardAccountUi, advance: () => Promise<void>): Promise<void> => {
    const signal = host.view.getAbortSignal();
    const isCurrent = (): boolean => !signal?.aborted && host.view.isDomUsable();
    if (!isCurrent()) return;
    const ui = host.view.requireUi();
    const fields = readWizardAccountFields(account.form);

    const validationError = resolveSubmitValidationError(fields);
    if (validationError) {
        host.view.syncAccountError(account, validationError);
        return;
    }

    host.view.state.isBusy = true;
    host.view.state.accountSubmissionPending = true;
    beginLoadingButton(ui.navNextButton);
    host.view.syncNavigation(ui, 'account');

    try {
        if (await createWizardAccount(host, account, fields, isCurrent)) await advance();
    } finally {
        host.view.state.isBusy = false;
        host.view.state.accountSubmissionPending = false;
        clearLoadingButtonIfNeeded(ui.navNextButton);
        if (isCurrent()) {
            host.view.syncCurrentNavigation();
            host.completion.reconcileSetupCompletion();
        }
    }
};

const handleWizardAccountInput = (host: WizardPageServiceHost, account: WizardAccountUi): void => {
    const fields = readWizardAccountFields(account.form);
    host.view.syncAccountError(account, resolveLiveValidationError(fields));
};

export { handleWizardAccountInput, handleWizardAccountSubmission };
