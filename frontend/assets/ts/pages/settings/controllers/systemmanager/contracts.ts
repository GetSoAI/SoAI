/* SoAI - Settings page system manager contracts [frontend/assets/ts/pages/settings/controllers/systemmanager/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ConversationDeleteAllResponse } from '@core/api/contracts/webuiConversationContracts.ts';
import type { MessageResponse } from '@core/api/contracts/systemContracts.ts';
import type { FactoryResetResponse } from '@core/api/contracts/adminContracts.ts';
import type { ApplicationRestartResponse } from '@core/api/contracts/powerContracts.ts';
import type { PasswordVaultResetResponse } from '@core/api/contracts/webuiUserContracts.ts';
import type { PresetResetResponse } from '@core/presets/contracts.ts';
import type { DomEventHost, DomMutationHost, DomQueryHost, ExecutionHost, NotificationHost } from '@core/ui/controllerHosts.ts';

type SettingsPreferenceResetType = 'preferences' | 'appearance';

export type { SettingsPreferenceResetType };

interface SystemManagerDependencies {
    host: SystemManagerHost;
}

type SystemManagerActionId = 'settings.system.resetAclPolicy' | 'settings.system.resetAppearance' | 'settings.system.resetMetrics' | 'settings.system.resetHardwareHistory' | 'settings.system.resetPageLayouts' | 'settings.system.resetPreferences' | 'settings.system.resetChatPresets' | 'settings.system.clearPromptHistory' | 'settings.system.resetRecentSearches' | 'settings.system.deleteAllConversations' | 'settings.system.resetToolApprovalPermissions' | 'settings.system.resetPasswordManager' | 'settings.system.resetConfiguration' | 'settings.system.factoryReset';

interface SystemActionConfig {
    id: string;
    actionId: SystemManagerActionId;
    title: string;
    description: string;
    enabled: boolean;
    unsupported?: string;
    buttonLabel?: string;
    className?: string;
}

interface SystemManagerApiHost {
    resetUiPreferencesRemote: () => Promise<MessageResponse>;
    resetUiPreferencesLocal: (options: { preserveWizardState: boolean }) => void;
    resetAppearancePreferences: () => Promise<void>;
    resetAclPolicy: () => Promise<void>;
    refreshAclPolicyAfterReset: () => Promise<void> | void;
    resetMetrics: () => Promise<MessageResponse>;
    resetHardwareHistory: () => Promise<MessageResponse>;
    resetMovablePageLayouts: () => void;
    resetChatPresets: () => Promise<PresetResetResponse>;
    resetRecentSearches: () => void;
    clearPromptHistory: () => Promise<void>;
    deleteAllConversations: () => Promise<ConversationDeleteAllResponse>;
    resetToolApprovalPermissions: () => Promise<MessageResponse>;
    resetPasswordVault: () => Promise<PasswordVaultResetResponse>;
    resetConfiguration: () => Promise<ApplicationRestartResponse>;
    factoryReset: () => Promise<FactoryResetResponse>;
    getWallpaperOverlay: () => number;
    getSolidBackground: () => string | null;
}

interface SystemManagerDomHost extends DomMutationHost, DomQueryHost, DomEventHost {
    setUIValue: (target: string | Element, value: string | null | undefined, options?: { attribute?: string }) => void;
}

interface SystemManagerExecutionHost extends ExecutionHost {
    withButtonDisabled: <T>(btn: Element, functionValue: () => Promise<T>, options?: { keepDisabled?: boolean }) => Promise<T>;
    confirmAndExecute: NonNullable<ExecutionHost['confirmAndExecute']>;
}

interface SystemManagerWorkflowHost {
    acquirePreferencesMutation: () => (() => void) | null;
    canRunSystemAction: (action: SystemManagerActionId) => boolean;
    setTimer: (functionValue: () => void, delay: number) => number;
    clearTimer: (timerId: number | null | undefined) => void;
    applyWallpaperOverlay: (value: string) => void;
    refreshWallpaperPreview: () => void;
    scheduleWallpaperRefresh: () => void;
    preparePreferencesResetRefresh: (type: SettingsPreferenceResetType) => () => Promise<void>;
    filterSettings: () => void;
    showRestartOverlay: (value: string) => void;
}

interface SystemManagerHost {
    api: SystemManagerApiHost;
    view: SystemManagerDomHost;
    execution: SystemManagerExecutionHost;
    notifications: NotificationHost;
    workflow: SystemManagerWorkflowHost;
}

interface ResetActionExecutionContext {
    host: SystemManagerHost;
    button: HTMLButtonElement;
}

export type { ResetActionExecutionContext, SystemActionConfig, SystemManagerActionId, SystemManagerApiHost, SystemManagerDependencies, SystemManagerDomHost, SystemManagerExecutionHost, SystemManagerHost };

export class BrowserPreferenceResetFailure extends AggregateError {
    constructor(
        readonly failedFields: string[],
        errors: Error[]
    ) {
        super(errors, 'Browser preferences could not be reset');
    }
}
