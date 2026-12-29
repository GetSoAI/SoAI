/* SoAI - Studio configuration modal session, save and preset library ownership [frontend/assets/ts/pages/studio/modals/configurationController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { type StudioPresetSectionId } from '@core/api/contracts/studioPresetContracts.ts';
import { bindPageActionDispatcher } from '@core/dom/dataActionBinding.ts';
import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { isNetworkError } from '@core/apiError.ts';
import { deepEqual } from '@core/primitives/equality.ts';
import { readStudioConfiguration, STUDIO_CONFIGURATION_FIELD } from '@core/studio/configurationPreference.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { createStudioConfigurationForm, requireField } from '@pages/studio/modals/configurationFormDomain.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { createFormChangeSurfaceTracker, type FormChangeSurfaceTracker } from '@core/forms/formChangeSurfaceTracker.ts';
import { i18n } from '@core/i18n/index.ts';
import { EVENT_CHANGE } from '@core/languageservice/constants.ts';
import { attachBeforeCloseConfirmationGuard, attachPendingOperationCloseGuard } from '@core/modals/closeGuard.ts';
import { requireModalPresenter } from '@core/modals/modalPresenter.ts';
import { runModalSession } from '@core/modals/modalSession.ts';
import { showUnsavedChangesConfirmation } from '@core/modals/unsavedChangesConfirmation.ts';
import type { PresetNotificationType } from '@core/presets/library/contracts.ts';
import { bindPresetLibraryInputs } from '@core/presets/library/inputs.ts';
import { PresetLibraryController } from '@core/presets/library/PresetLibraryController.ts';
import { createSaveController, OperationGate, SAVE_HEADER_PRIORITY_MODAL } from '@core/save/public.ts';
import { TabsComponent } from '@core/ui/controls/Tabs.ts';
import { createCollectionNoticeAction, renderCollectionNotice } from '@core/ui/collectionFeedback.ts';
import { isStudioActionId, STUDIO_ACTIONS, type StudioActionId } from '@pages/studio/actions.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { PresetEndpoints } from '@core/presets/endpoints.ts';
import type { StudioDraft, StudioMode, StudioPreferences } from '@pages/studio/contracts/sessionDomain.ts';
import { isStudioConfigurationTab, STUDIO_CONFIGURATION_FIELDS, STUDIO_CONFIGURATION_MODAL, STUDIO_CONFIGURATION_TABS, studioConfigurationTabLabel, type StudioConfigurationTab } from '@pages/studio/modals/configurationModal.ts';
import { createStudioNotificationPreference } from '@pages/studio/modals/notificationPreferenceDomain.ts';
import { STUDIO_PRESET_LIBRARY_DEFINITION } from '@pages/studio/modals/presetLibraryDomain.ts';
import { showStudioInlineWarning } from '@pages/studio/rendering/composerElementsWidget.ts';
import { createStudioPresetPort, type StudioDisplayStage } from '@pages/studio/services/presetPortDomain.ts';
import { DEFAULT_STUDIO_PREFERENCES, decodeStudioPreferences, serializeStudioPreferences } from '@pages/studio/state/preferencesState.ts';

type StudioConfigurationOperation = 'save' | 'preset';

const TRACKED_PANELS: readonly StudioConfigurationTab[] = ['general', 'display'];

interface StudioConfigurationHost extends Pick<StudioPageHost, 'owner' | 'state' | 'feedback' | 'run' | 'preferencesApi'> {
    readonly storage: Pick<StudioPageHost['storage'], 'getAuthenticatedIdentity' | 'saveStudioConfiguration'>;
    readonly presets: PresetEndpoints<StudioPresetSectionId>;
    readonly toggle: HTMLButtonElement;
}

interface StudioConfigurationHooks {
    applyPreferences(previous: StudioPreferences, next: StudioPreferences): void;
    replaceDraft(draft: StudioDraft, mode: StudioMode): void;
}

class StudioConfigurationController {
    readonly #host: StudioConfigurationHost;
    readonly #hooks: StudioConfigurationHooks;
    readonly #gate = new OperationGate<StudioConfigurationOperation>('StudioConfigurationOperationGate');
    #tab: StudioConfigurationTab = 'general';
    #tabs: TabsComponent | null = null;
    #session: AbortController | null = null;
    #syncAccess: (() => void) | null = null;

    constructor(host: StudioConfigurationHost, hooks: StudioConfigurationHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    open(tab: StudioConfigurationTab = this.#tab): void {
        if (this.#session !== null) {
            this.#tabs?.setActiveTab(tab);
            return;
        }
        const session = new AbortController();
        this.#session = session;
        this.#tab = tab;
        this.#setToggleActive(true);
        this.#host.run('StudioConfiguration', async () => {
            try {
                await runModalSession<void>({ owner: this.#host.owner, presenter: requireModalPresenter(), modalId: STUDIO_CONFIGURATION_MODAL, signal: session.signal, onAlreadyOpen: 'replace', initialResult: undefined, initialize: ({ modal, signal }) => this.#initialize(modal, signal) });
            } finally {
                if (this.#session === session) this.#session = null;
                this.#setToggleActive(false);
            }
        });
    }

    dispose(): void {
        const session = this.#session;
        this.#session = null;
        session?.abort();
    }

    syncAccess(): void {
        this.#syncAccess?.();
    }

    #initialize(modal: HTMLElement, signal: AbortSignal): { dispose: () => Promise<void> } {
        const host = this.#host;
        const form = createStudioConfigurationForm(modal);
        const presetWarning = requireField(modal, 'preset-warning', HTMLElement);
        setPresenceHidden(presetWarning, true, { animate: false });
        form.write(host.state.preferences);
        form.sync(false);
        const notificationsInput = requireField(modal, STUDIO_CONFIGURATION_FIELDS.notifications, HTMLInputElement);
        const trackers: FormChangeSurfaceTracker[] = TRACKED_PANELS.map((panel) => createFormChangeSurfaceTracker(requireField(modal, `${panel}-fields`, HTMLElement), form.trackedValue, notificationsInput));
        const hasChanges = (): boolean => trackers.some((tracker) => tracker.hasChanges());
        const captureBaseline = (): void => trackers.forEach((tracker) => tracker.captureBaseline());
        captureBaseline();
        let preferencesSaved = false;
        const notifications = createStudioNotificationPreference({
            input: notificationsInput,
            host,
            signal,
            isLocked: () => this.#gate.activeOperation() !== null,
            reportSaveFailure: () => {
                const reason = i18n.t('studio.configuration.notificationsSaveFailed');
                if (preferencesSaved) host.feedback.warning(i18n.t('settings.notifications.partialSave', { reason }));
                else host.feedback.error(reason);
            }
        });
        const save = createSaveController({
            owner: host.owner,
            headerContextId: STUDIO_CONFIGURATION_MODAL,
            headerPriority: SAVE_HEADER_PRIORITY_MODAL,
            requestContextLabel: 'Studio configuration save',
            admission: {
                canAcquire: () => this.#gate.canAcquire(),
                acquire: () => {
                    const release = this.#gate.acquire('save');
                    if (release !== null) preferencesSaved = false;
                    return release;
                }
            },
            units: [
                {
                    id: 'studio-preferences',
                    hasChanges,
                    save: async () => {
                        const next = await this.#persist(form.read(), signal);
                        if (next === null || signal.aborted) return { type: 'stop' };
                        accept(next);
                        preferencesSaved = true;
                        return undefined;
                    }
                },
                notifications.unit
            ],
            onSaveComplete: () => host.feedback.success(i18n.t('studio.configuration.saved'))
        });
        const saveButton = requireField(modal, 'save', HTMLButtonElement);
        save.attach({ resolveSaveButtons: () => [saveButton], busyRoots: [modal], autoNotifyRoot: modal });
        const notifyChanges = (): void => {
            if (signal.aborted) return;
            form.sync(this.#gate.activeOperation() !== null);
            trackers.forEach((tracker) => tracker.sync());
            notifications.sync();
            save.notifyChanged();
        };
        this.#syncAccess = notifyChanges;
        modal.ownerDocument.defaultView?.addEventListener(EVENT_CHANGE, notifyChanges, { signal });
        notifyChanges();
        host.run('StudioNotificationPreference', async () => {
            await notifications.load();
            if (!signal.aborted) notifyChanges();
        });
        const unsubscribeGate = this.#gate.subscribe(notifyChanges);
        modal.addEventListener('input', notifyChanges, { signal });
        modal.addEventListener('change', notifyChanges, { signal });
        const accept = (next: StudioPreferences): void => {
            this.#commit(next);
            form.write(next);
            captureBaseline();
            notifyChanges();
            this.#renderCorruptNotice(modal);
        };
        const display: StudioDisplayStage = {
            read: form.read,
            write: (preferences) => {
                form.write(preferences);
                notifyChanges();
            },
            hasChanges
        };
        const library = new PresetLibraryController<StudioPresetSectionId>(STUDIO_PRESET_LIBRARY_DEFINITION, {
            owner: host.owner,
            root: modal,
            api: host.presets,
            configuration: createStudioPresetPort({ state: host.state, display, replaceDraft: (draft, mode) => this.#hooks.replaceDraft(draft, mode) }),
            acquireOperation: () => this.#gate.acquire('preset'),
            isOperationPending: () => this.#gate.activeOperation() !== null,
            subscribeOperation: (listener) => this.#gate.subscribe(listener),
            runTask: async (_operationId, task) => await task(),
            show: (message, type) => this.#show(message, type, presetWarning)
        });
        bindPresetLibraryInputs(STUDIO_PRESET_LIBRARY_DEFINITION, modal, () => library, signal);
        bindPageActionDispatcher({ root: modal, signal, label: 'StudioConfiguration', isAction: isStudioActionId, assertKnownActions: false, events: { click: { mouseButton: 'primary', preventDefault: 'never', onAction: ({ action, actionElement }) => this.#action(action, actionElement, library, accept, signal) } } });
        const presenter = requireModalPresenter();
        const isPending = (): boolean => this.#gate.activeOperation() !== null;
        const detachPending = attachPendingOperationCloseGuard({ modal, presenter, isPending });
        const detachDirty = attachBeforeCloseConfirmationGuard({ modal, presenter, modalId: STUDIO_CONFIGURATION_MODAL, shouldConfirmClose: () => !isPending() && (hasChanges() || notifications.unit.hasChanges() || library.hasOpenEditor()), confirmClose: () => showUnsavedChangesConfirmation({ owner: host.owner }) });
        this.#renderCorruptNotice(modal);
        const tabs = this.#createTabs(modal, library);
        library.open(signal);
        void tabs
            .initialize()
            .then(() => {
                if (!signal.aborted) this.#activate(modal, this.#tab, library);
            })
            .catch((error) => host.feedback.handle(ensureError(error), 'StudioConfigurationTabs'));
        return {
            dispose: async (): Promise<void> => {
                if (this.#syncAccess === notifyChanges) this.#syncAccess = null;
                unsubscribeGate();
                detachPending();
                detachDirty();
                library.dispose();
                save.dispose();
                trackers.forEach((tracker) => tracker.clear());
                notifications.clear();
                if (this.#tabs === tabs) this.#tabs = null;
                await tabs.destroy();
            }
        };
    }

    #createTabs(modal: HTMLElement, library: PresetLibraryController<StudioPresetSectionId>): TabsComponent {
        const tabs = new TabsComponent(requireField(modal, 'tabs', HTMLElement), {
            tabs: STUDIO_CONFIGURATION_TABS.map((tab) => ({ id: tab, label: studioConfigurationTabLabel(tab) })),
            activeTab: this.#tab,
            className: 'tabs',
            onTabChange: (active) => {
                if (isStudioConfigurationTab(active)) this.#activate(modal, active, library);
            }
        });
        this.#tabs = tabs;
        return tabs;
    }

    #activate(modal: HTMLElement, tab: StudioConfigurationTab, library: PresetLibraryController<StudioPresetSectionId>): void {
        this.#tab = tab;
        for (const candidate of STUDIO_CONFIGURATION_TABS) requireField(modal, `${candidate}-content`, HTMLElement).classList.toggle('is-active', candidate === tab);
        if (tab === 'presets') library.enterTab();
    }

    async #persist(next: StudioPreferences | null, signal: AbortSignal): Promise<StudioPreferences | null> {
        const { storage, state, feedback, preferencesApi } = this.#host;
        const baseline = serializeStudioPreferences(state.preferences);
        const desired = serializeStudioPreferences(next ?? DEFAULT_STUDIO_PREFERENCES);
        const patch: JsonObject = {};
        for (const [field, value] of Object.entries(desired)) {
            if (field !== 'version' && !deepEqual(value, baseline[field])) patch[field] = value;
        }
        try {
            const result = await storage.saveStudioConfiguration(signal, async (userId) => {
                const recover = (preferences: JsonObject): JsonObject => {
                    const saved = readStudioConfiguration(preferences);
                    if (saved === undefined) throw new Error('Studio configuration acknowledgement is missing.');
                    const record = serializeStudioPreferences(decodeStudioPreferences(saved, false));
                    const submitted = next === null ? desired : patch;
                    if (!Object.entries(submitted).every(([field, value]) => deepEqual(value, record[field]))) throw new Error('Studio configuration was not acknowledged.');
                    return record;
                };
                try {
                    return recover(await preferencesApi.update({ settings: { [STUDIO_CONFIGURATION_FIELD]: next === null ? null : patch } }, { intendedUserId: userId, signal }));
                } catch (error) {
                    if (signal.aborted || !isNetworkError(error)) throw error;
                    return recover(await preferencesApi.get({ signal }));
                }
            });
            return decodeStudioPreferences(result, false);
        } catch (error) {
            if (!signal.aborted) {
                feedback.handle(ensureError(error), 'StudioConfigurationSave');
                feedback.error(i18n.t('studio.configuration.saveFailed'));
            }
            return null;
        }
    }

    #commit(next: StudioPreferences): void {
        const { state } = this.#host;
        const previous = state.preferences;
        state.preferences = next;
        state.preferencesCorrupt = false;
        this.#hooks.applyPreferences(previous, next);
    }

    #action(action: StudioActionId, element: HTMLElement, library: PresetLibraryController<StudioPresetSectionId>, accept: (preferences: StudioPreferences) => void, signal: AbortSignal): void {
        if (action === STUDIO_ACTIONS.resetPreferences) {
            this.#host.run('StudioConfigurationReset', async () => {
                if (signal.aborted) return;
                const release = this.#gate.acquire('save');
                if (release === null) return;
                try {
                    const next = await this.#persist(null, signal);
                    if (!signal.aborted && next !== null) accept(next);
                } finally {
                    release();
                }
            });
        } else if (action === STUDIO_ACTIONS.newPreset) library.newPreset();
        else if (action === STUDIO_ACTIONS.applyPreset) library.applyPreset(element);
        else if (action === STUDIO_ACTIONS.replacePreset) library.editPreset(element, 'replace');
        else if (action === STUDIO_ACTIONS.renamePreset) library.editPreset(element, 'rename');
        else if (action === STUDIO_ACTIONS.removePreset) library.removePreset(element);
        else if (action === STUDIO_ACTIONS.submitPresetEditor) library.submitEditor();
        else if (action === STUDIO_ACTIONS.cancelPresetEditor) library.cancelEditor();
        else if (action === STUDIO_ACTIONS.reviewPresetEditor) library.reviewEditor();
        else if (action === STUDIO_ACTIONS.resetPresets) library.resetLibrary();
    }

    #renderCorruptNotice(modal: HTMLElement): void {
        const surface = requireField(modal, 'general-notice', HTMLElement);
        renderCollectionNotice(surface, this.#host.state.preferencesCorrupt ? { tone: 'warning', title: i18n.t('studio.configuration.title'), detail: i18n.t('studio.configuration.corruptNotice'), actions: [createCollectionNoticeAction(modal.ownerDocument, STUDIO_ACTIONS.resetPreferences, i18n.t('studio.configuration.resetPreferences'))] } : null);
    }

    #show(message: string, type: PresetNotificationType, warning: HTMLElement): void {
        const { feedback } = this.#host;
        if (type === 'warning') {
            showStudioInlineWarning(warning, message);
            return;
        }
        setPresenceHidden(warning, true);
        if (type === 'error') feedback.error(message);
        else if (type === 'success') feedback.success(message);
        else feedback.info(message);
    }

    #setToggleActive(active: boolean): void {
        const toggle = this.#host.toggle;
        toggle.classList.toggle('is-active', active);
        toggle.setAttribute('aria-expanded', active ? 'true' : 'false');
    }
}

export { StudioConfigurationController };
export type { StudioConfigurationHooks, StudioConfigurationHost };
