/* SoAI - Settings page control layer system manager controller [frontend/assets/ts/pages/settings/controllers/systemmanager/controller.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ConfirmationOptions } from '@core/ui/modals/dialogs/types.ts';
import { BrowserPreferenceResetFailure, type SettingsPreferenceResetType, type ResetActionExecutionContext } from '@pages/settings/controllers/systemmanager/contracts.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { executeConfirmedButtonAction } from '@pages/settings/controllers/page/confirmedactionexecution/service.ts';
import { executeConfirmedReset, showResetOperationFailure } from '@pages/settings/controllers/systemmanager/confirmedresetexecution/service.ts';
import { refreshWallpaperFromState } from '@pages/settings/controllers/systemmanager/wallpaperStateRefreshController.ts';

interface PreferenceResetExecution extends ResetActionExecutionContext {
    type: SettingsPreferenceResetType;
    boundaryName: string;
    confirmation: Omit<ConfirmationOptions, 'owner'>;
    action: () => Promise<void>;
    successMessage: string;
    failureMessage: () => string;
}

const executePreferenceReset = async (options: PreferenceResetExecution): Promise<void> => {
    const { host, button } = options;
    const release = host.workflow.acquirePreferencesMutation();
    if (!release) return;
    try {
        await executeConfirmedReset(
            { host, button },
            options.boundaryName,
            options.confirmation,
            async () => {
                const refresh = host.workflow.preparePreferencesResetRefresh(options.type);
                await options.action();
                try {
                    await refresh();
                } catch (error) {
                    if (error instanceof BrowserPreferenceResetFailure) refreshWallpaperFromState(host);
                    throw error;
                }
                refreshWallpaperFromState(host);
            },
            options.successMessage,
            (error) => (error instanceof BrowserPreferenceResetFailure ? i18n.t('settings.notifications.partialSave', { reason: error.failedFields.map((field) => (field === 'desktopNotificationsEnabled' ? i18n.t('settings.preferences.behavior.desktop') : i18n.t('settings.preferences.behavior.awake'))).join(', ') }) : options.failureMessage())
        );
    } finally {
        release();
    }
};

const executeResetPreferences = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    await executePreferenceReset({
        host,
        button,
        type: 'preferences',
        boundaryName: 'settings:resetPreferences',
        confirmation: {
            title: i18n.t('settings.system.preferencesReset.confirmTitle'),
            message: i18n.t('settings.system.preferencesReset.confirmMessage'),
            irreversible: true,
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'danger'
        },
        action: async () => {
            await host.api.resetUiPreferencesRemote();
            host.api.resetUiPreferencesLocal({ preserveWizardState: true });
        },
        successMessage: i18n.t('settings.notifications.preferencesResetSuccess'),
        failureMessage: () => i18n.t('settings.notifications.preferencesResetFailed')
    });
};

const executeResetAclPolicy = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    return executeConfirmedReset(
        { host, button },
        'settings:resetAclPolicy',
        {
            title: i18n.t('settings.system.aclPolicyReset.confirmTitle'),
            message: i18n.t('settings.system.aclPolicyReset.confirmMessage'),
            irreversible: true,
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'danger'
        },
        async () => {
            await host.api.resetAclPolicy();
        },
        i18n.t('settings.notifications.aclPolicyResetSuccess'),
        () => i18n.t('settings.notifications.aclPolicyResetFailed'),
        async () => await host.api.refreshAclPolicyAfterReset()
    );
};

const executeResetAppearance = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    await executePreferenceReset({
        host,
        button,
        type: 'appearance',
        boundaryName: 'settings:resetAppearance',
        confirmation: {
            title: i18n.t('settings.system.appearanceReset.confirmTitle'),
            message: i18n.t('settings.system.appearanceReset.confirmMessage'),
            irreversible: true,
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'danger'
        },
        action: () => host.api.resetAppearancePreferences(),
        successMessage: i18n.t('settings.notifications.appearanceResetSuccess'),
        failureMessage: () => i18n.t('settings.notifications.appearanceResetFailed')
    });
};

const executeResetMetrics = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    return executeConfirmedReset(
        { host, button },
        'settings:resetMetrics',
        {
            title: i18n.t('settings.system.metricsReset.confirmTitle'),
            message: i18n.t('settings.system.metricsReset.confirmMessage'),
            irreversible: true,
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'delete'
        },
        async () => {
            await host.api.resetMetrics();
        },
        i18n.t('settings.notifications.metricsResetSuccess'),
        () => i18n.t('settings.notifications.metricsResetFailed')
    );
};

const executeResetHardwareHistory = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    return executeConfirmedReset(
        { host, button },
        'settings:resetHardwareHistory',
        {
            title: i18n.t('settings.system.hardwareHistoryReset.confirmTitle'),
            message: i18n.t('settings.system.hardwareHistoryReset.confirmMessage'),
            irreversible: true,
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'delete'
        },
        async () => {
            await host.api.resetHardwareHistory();
        },
        i18n.t('settings.notifications.hardwareHistoryResetSuccess'),
        () => i18n.t('settings.notifications.hardwareHistoryResetFailed')
    );
};

const executeClearPromptHistory = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    return executeConfirmedReset(
        { host, button },
        'settings:clearPromptHistory',
        {
            title: i18n.t('settings.system.promptHistoryClear.confirmTitle'),
            message: i18n.t('settings.system.promptHistoryClear.confirmMessage'),
            irreversible: true,
            confirmText: i18n.t('settings.system.promptHistoryClear.button'),
            cancelText: i18n.t('common.cancel'),
            variant: 'delete'
        },
        async () => {
            await host.api.clearPromptHistory();
        },
        i18n.t('chat.promptHistory.cleared'),
        () => i18n.t('chat.promptHistory.clearFailed')
    );
};

const executeResetToolApprovalPermissions = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    return executeConfirmedReset(
        { host, button },
        'settings:resetToolApprovalPermissions',
        {
            title: i18n.t('settings.system.toolApprovalPermissionsReset.confirmTitle'),
            message: i18n.t('settings.system.toolApprovalPermissionsReset.confirmMessage'),
            irreversible: true,
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'delete'
        },
        async () => {
            await host.api.resetToolApprovalPermissions();
        },
        i18n.t('chat.toolApproval.permissionsReset'),
        () => i18n.t('chat.toolApproval.permissionsResetFailed')
    );
};

const executeResetPasswordManager = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    let deletedCredentials = 0;
    let clearedSecretHandles = 0;
    await executeConfirmedButtonAction({
        host: host.execution,
        button,
        boundaryName: 'settings:resetPasswordManager',
        confirmOptions: {
            title: i18n.t('settings.system.passwordManagerReset.confirmTitle'),
            message: i18n.t('settings.system.passwordManagerReset.confirmMessage'),
            irreversible: true,
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'delete'
        },
        action: async (): Promise<null> => {
            const response = await host.api.resetPasswordVault();
            deletedCredentials = response.deletedCredentials;
            clearedSecretHandles = response.clearedSecretHandles;
            return null;
        },
        afterSuccess: () => {
            host.notifications.feedback.show(
                i18n.t('settings.notifications.passwordManagerResetSuccess', {
                    deletedCredentials,
                    clearedSecretHandles
                }),
                'success'
            );
        },
        onError: (error) => {
            const runtimeError = ensureError(error);
            showResetOperationFailure(host, runtimeError, i18n.t('settings.notifications.passwordManagerResetFailed'));
        }
    });
};

const executeConfigurationReset = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    await executeConfirmedButtonAction({
        host: host.execution,
        button,
        boundaryName: 'settings:resetConfiguration',
        confirmOptions: {
            title: i18n.t('settings.system.configurationReset.confirmTitle'),
            message: i18n.t('settings.system.configurationReset.confirmMessage'),
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'danger'
        },
        action: async (): Promise<null> => {
            await host.api.resetConfiguration();
            return null;
        },
        afterSuccess: () => {
            host.workflow.showRestartOverlay('restart-application');
        },
        onActionError: (runtimeError): void => {
            showResetOperationFailure(host, runtimeError, i18n.t('settings.notifications.configurationResetFailed'));
        },
        keepDisabled: true
    });
};

const executeFactoryReset = async ({ host, button }: ResetActionExecutionContext): Promise<void> => {
    await host.execution.confirmAndExecute(
        'settings:showFactoryResetConfirmation',
        {
            title: i18n.t('settings.system.factoryReset.confirmModal1.title'),
            message: i18n.t('settings.system.factoryReset.confirmModal1.message'),
            irreversible: true,
            description: i18n.t('settings.system.factoryReset.confirmModal1.description'),
            descriptionAllowHTML: true,
            confirmText: i18n.t('settings.system.resetButtonLabel'),
            cancelText: i18n.t('common.cancel'),
            variant: 'delete'
        },
        async (): Promise<null> => {
            await executeConfirmedButtonAction({
                host: host.execution,
                button,
                boundaryName: 'settings:executeFactoryReset',
                confirmOptions: {
                    title: i18n.t('settings.system.factoryReset.confirmModal2.title'),
                    message: i18n.t('settings.system.factoryReset.confirmModal2.message'),
                    irreversible: true,
                    description: i18n.t('settings.system.factoryReset.confirmModal2.description'),
                    descriptionAllowHTML: true,
                    confirmText: i18n.t('settings.system.resetButtonLabel'),
                    cancelText: i18n.t('common.cancel'),
                    variant: 'delete'
                },
                action: async (): Promise<null> => {
                    await host.api.factoryReset();
                    return null;
                },
                successMessage: i18n.t('settings.notifications.factoryResetSuccess'),
                afterSuccess: () => {
                    host.workflow.showRestartOverlay('restart-application');
                },
                onActionError: (runtimeError): void => {
                    showResetOperationFailure(host, runtimeError, null);
                },
                keepDisabled: true
            });
            return null;
        },
        null,
        null,
        null
    );
};

export { executeClearPromptHistory, executeConfigurationReset, executeFactoryReset, executeResetAclPolicy, executeResetAppearance, executeResetHardwareHistory, executeResetMetrics, executeResetPasswordManager, executeResetPreferences, executeResetToolApprovalPermissions };
