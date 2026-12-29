/* SoAI - Settings page service [frontend/assets/ts/pages/settings/controllers/page/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { getEventHub } from '@core/environment/public.ts';
import { EVENT_CHANGE } from '@core/languageservice/constants.ts';
import { isPresentationOwnerCurrent } from '@core/presentationOwner.ts';
import { buildSignalRequestOptions } from '@core/api/requestOptions.ts';
import { requireSpeechSetup } from '@core/speechsetup/service.ts';
import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { toJsonCompatibleObject } from '@core/primitives/clone.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { isPlainObject } from '@core/typeGuards.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { UI_IDS, createAdvancedSettingsRenderer, markSettingsCapabilityFailed, markSettingsCapabilityReady, markSettingsCapabilityRefreshing, settleSettingsCapability } from '@features/settings/public.ts';
import { resolveTabManager } from '@pages/settings/controllers/page/normalTabRendering.ts';
import { isNormalTabVisible, canManageInstanceIdentity, canManageSpeechModel, hasSettingsAction, isSettingsNormalTabVisibleById, refreshAccessState } from '@pages/settings/controllers/page/settingsAccessController.ts';
import { createUserSnapshot } from '@pages/settings/controllers/usersmanager/state.ts';
import { PreferencesManager } from '@pages/settings/controllers/PreferencesManager.ts';
import { createPreferencesManagerHost } from '@pages/settings/controllers/page/managerhosts/adapters.ts';
import { createCoreSettingsManagers } from '@pages/settings/controllers/page/adapters.ts';
import type { SettingsManagerCallbacks, SettingsRuntimeContext } from '@pages/settings/controllers/page/contracts.ts';
import { createAdminSettingsManagers } from '@pages/settings/controllers/page/effects.ts';
import { createUiPrefsSnapshot } from '@pages/settings/controllers/page/loadDataMappers.ts';
import { updateSecurityTabNotifyBadge } from '@pages/settings/controllers/page/securityTabBadgeController.ts';
import type { SettingsPageState } from '@pages/settings/controllers/page/state.ts';

interface SettingsDataCallbacks extends SettingsManagerCallbacks {
    createAllTabs: () => Promise<void>;
    renderAllContent: () => void;
}
const requestInstanceIdentity = (page: SettingsRuntimeContext, state: SettingsPageState, requestOptions: ReturnType<typeof buildSignalRequestOptions>) => {
    return canManageInstanceIdentity(page, state) ? page.owners.api.system.health(requestOptions) : Promise.resolve(null);
};
const getElement = (page: SettingsRuntimeContext, state: SettingsPageState, id: string): Element | null => {
    if (!id) {
        return null;
    }
    const cached = state.uiCache.get(id);
    if (cached && document.contains(cached)) {
        return cached;
    }
    state.uiCache.delete(id);
    const found = page.owners.pageDom.optional(id);
    if (found) {
        state.uiCache.set(id, found);
    }
    return found;
};
const resetElementCache = (state: SettingsPageState): void => {
    state.uiCache.clear();
};

const setupManagersEventListeners = (page: SettingsRuntimeContext, state: SettingsPageState): void => {
    for (const definition of page.edition.normalTabs) {
        if (!isNormalTabVisible(page, state, definition)) continue;
        resolveTabManager(state, definition).setupEventListeners();
        if (definition.rendererId === 'preferences') {
            state.instanceIdentityManager?.setupEventListeners();
            state.speechModelSettingsManager?.setupEventListeners(state.grantedActions);
        }
    }
    syncSettingsSectionActivity(state, state.currentSection);
};

const syncSettingsSectionActivity = (state: SettingsPageState, activeTab: string): void => {
    state.usersManager?.setSectionActive(activeTab === 'users');
    state.apiKeysManager?.setSectionActive(activeTab === 'api-keys');
    state.mcpManager?.setSectionActive(activeTab === 'mcp');
};

const disposeManagers = (state: SettingsPageState): void => {
    const failures: Error[] = [];
    runCleanupStepCollectingFailure(() => state.uiPreferencesCleanup?.(), failures);
    state.uiPreferencesCleanup = null;
    runCleanupStepCollectingFailure(() => state.formManager?.cleanup(), failures);
    state.formManager = null;
    for (const manager of [...state.productManagers.values(), state.backupManager, state.messagingManager, state.mcpManager, state.securityManager, state.licensingManager, state.connectManager, state.externalAccountsManager, state.apiKeysManager, state.aclManager, state.themeManager, state.preferencesManager, state.instanceIdentityManager, state.speechModelSettingsManager, state.systemManager, state.usersManager]) {
        if (manager) runCleanupStepCollectingFailure(() => manager.dispose(), failures);
    }
    state.preferencesManager = null;
    state.instanceIdentityManager = null;
    state.speechModelSettingsManager = null;
    state.themeManager = null;
    state.usersManager = null;
    state.aclManager = null;
    state.apiKeysManager = null;
    state.securityManager = null;
    state.licensingManager = null;
    state.connectManager = null;
    state.mcpManager = null;
    state.externalAccountsManager = null;
    state.messagingManager = null;
    state.backupManager = null;
    state.systemManager = null;
    state.productManagers = new Map();
    throwCollectedCleanupFailures(failures);
};

const resolveAdvancedRenderer = (state: SettingsPageState) => {
    if (state.advancedRenderer) {
        return state.advancedRenderer;
    }
    state.advancedRenderer = createAdvancedSettingsRenderer({
        excludeSections: new Set<string>()
    });
    return state.advancedRenderer;
};

const observeUiPreferences = (page: SettingsRuntimeContext, state: SettingsPageState, notifySaveChanged: () => void): void => {
    state.uiPreferencesCleanup?.();
    const manager = state.uiPrefsManager;
    if (!manager) throw new Error('Settings UI preferences manager is not initialized');
    const epoch = page.owners.auth.authEpoch;
    const owner = page.owners.pageContext.presentationOwner;
    let active = true;
    const disposers: Array<() => void> = [];
    const dispose = (): void => {
        if (!active) return;
        active = false;
        if (state.uiPreferencesCleanup === dispose) state.uiPreferencesCleanup = null;
        page.owners.pageResources.untrack(dispose);
        const failures: Error[] = [];
        for (const release of disposers.splice(0)) runCleanupStepCollectingFailure(release, failures);
        throwCollectedCleanupFailures(failures);
    };
    const reconcile = (): void => {
        if (!active || page.controls.isDestroyed() || page.owners.auth.authEpoch !== epoch || !isPresentationOwnerCurrent(owner) || state.uiPrefsManager !== manager) return;
        const snapshot = createUiPrefsSnapshot(page);
        if (manager.areValuesEqual(manager.originalData, snapshot)) return;
        manager.mergeRemotePatch(snapshot);
        state.preferencesManager?.syncUiPreferences();
        state.themeManager?.syncUiPreferences();
        state.dirtyStateManager?.refreshRenderedFields();
        notifySaveChanged();
    };
    try {
        disposers.push(page.owners.storage.browserPreferences.subscribe(reconcile));
        disposers.push(page.owners.storage.subscribeUiPreferenceChanges(reconcile));
        disposers.push(page.owners.pageResources.on(getEventHub(), EVENT_CHANGE, reconcile));
        state.uiPreferencesCleanup = dispose;
        page.owners.pageResources.track(dispose, dispose);
    } catch (error) {
        dispose();
        throw error;
    }
};

const loadData = async (page: SettingsRuntimeContext, state: SettingsPageState, callbacks: SettingsDataCallbacks, options: { signal?: AbortSignal | null; refreshAccess?: boolean } = {}): Promise<void> => {
    const signal = options.signal ?? null;
    const requestOptions = signal ? buildSignalRequestOptions({ signal }) : buildSignalRequestOptions();
    const content = getElement(page, state, UI_IDS.CONTENT);
    if (!content) throw new Error('Settings content container is required');
    setAriaBusy(content, true);
    try {
        throwIfAborted(signal);
        await page.owners.storage.ready;
        throwIfAborted(signal);
        if (options.refreshAccess !== false) {
            await refreshAccessState(page, state, signal);
        }
        throwIfAborted(signal);
        const currentUser = page.owners.auth.getCurrentUser();
        state.currentUserId = currentUser?.id != null ? String(currentUser.id) : null;

        const isAdmin = page.owners.auth.isAdmin();
        const canReadCoreConfig = hasSettingsAction(state, 'CONFIG_PATCH');
        state.uiPrefsManager = page.owners.services.createConfigurationManager();
        state.preferencesManager = new PreferencesManager({ host: createPreferencesManagerHost(page, state, callbacks) });
        const emptyCoreConfig: JsonObject = {};
        const coreConfigRequest = canReadCoreConfig ? page.owners.api.configs.get('core', requestOptions) : Promise.resolve(emptyCoreConfig);
        const instanceIdentityRequest = requestInstanceIdentity(page, state, requestOptions);
        const usersVisible = isSettingsNormalTabVisibleById(page, state, 'users');
        const usersResultRequest =
            usersVisible && isAdmin && hasSettingsAction(state, 'USER_ADMIN')
                ? settleSettingsCapability(async () => {
                      const users = await page.owners.api.webui.users.list(requestOptions);
                      return createUserSnapshot(users);
                  })
                : null;
        const aclPolicyResultRequest = isAdmin && hasSettingsAction(state, 'ACL_ADMIN') ? settleSettingsCapability(() => page.owners.api.webui.acl.getPolicy(requestOptions)) : null;
        if (isSettingsNormalTabVisibleById(page, state, 'security')) {
            state.securityAvailability = markSettingsCapabilityRefreshing(state.securityAvailability);
        }
        const speechRequest = canManageSpeechModel(state) && hasSettingsAction(state, 'PLUGIN_READ') ? settleSettingsCapability(() => requireSpeechSetup().ensureReady()) : null;
        const requests = Promise.all([coreConfigRequest, instanceIdentityRequest, usersResultRequest, aclPolicyResultRequest, speechRequest, state.preferencesManager.loadOcrPreference()]);
        const [coreConfig, instanceIdentity, usersResult, aclPolicyResult, speechResult] = await (signal ? raceWithAbortSignal(requests, signal) : requests);
        throwIfAborted(signal);
        if (!isPlainObject(coreConfig)) {
            throw new TypeError('SettingsPage expects core config response to be an object');
        }
        if (speechResult?.error) page.owners.feedback.handle(speechResult.error, 'Settings speech model load');
        state.coreConfig = toJsonCompatibleObject(coreConfig);
        state.instanceIdentity = instanceIdentity;
        if (usersResult?.succeeded && usersResult.value) {
            state.userSnapshot = usersResult.value;
            state.usersAvailability = markSettingsCapabilityReady();
        } else if (usersResult) {
            state.usersAvailability = markSettingsCapabilityFailed(state.usersAvailability);
            if (usersResult.error) page.owners.feedback.handle(usersResult.error, 'Settings users load');
        } else {
            state.userSnapshot = createUserSnapshot([]);
        }
        if (aclPolicyResult?.succeeded) {
            state.aclPolicy = aclPolicyResult.value;
            state.aclAvailability = markSettingsCapabilityReady();
        } else if (aclPolicyResult) {
            state.aclAvailability = markSettingsCapabilityFailed(state.aclAvailability);
            if (aclPolicyResult.error) page.owners.feedback.handle(aclPolicyResult.error, 'Settings ACL load');
        }
        state.uiPrefsManager.initialize(createUiPrefsSnapshot(page));
        state.uiPrefsManager.onChange(() => callbacks.notifySaveChanged());

        createCoreSettingsManagers(page, state, callbacks);
        createAdminSettingsManagers(page, state, callbacks);
        observeUiPreferences(page, state, callbacks.notifySaveChanged);
        throwIfAborted(signal);
        state.configManager = page.owners.services.createConfigurationManager();
        if (state.configManager) {
            state.configManager.initialize(state.coreConfig);
            state.configManager.onChange(() => callbacks.notifySaveChanged());
        }

        const preparation = callbacks.createAllTabs();
        await (signal ? raceWithAbortSignal(preparation, signal) : preparation);
        throwIfAborted(signal);
        callbacks.renderAllContent();
        callbacks.rebindConfigForm();
        callbacks.notifySaveChanged();
        updateSecurityTabNotifyBadge(page, state);
    } finally {
        if (!signal?.aborted) {
            setAriaBusy(content, false);
        }
    }
};

export { disposeManagers, getElement, loadData, observeUiPreferences, requestInstanceIdentity, resetElementCache, resolveAdvancedRenderer, setupManagersEventListeners, syncSettingsSectionActivity };
