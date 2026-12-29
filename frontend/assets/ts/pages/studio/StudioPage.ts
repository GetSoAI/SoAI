/* SoAI - Studio routed page [frontend/assets/ts/pages/studio/StudioPage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { studioWorkspaceConnectionHandlers } from '@pages/studio/services/workspaceConnectionDomain.ts';
import { removeWithPresence } from '@core/animations/presence/public.ts';
import { bindPageActionDispatcher } from '@core/dom/dataActionBinding.ts';
import { bindHoldGesture } from '@core/dom/holdGestureBinding.ts';
import { AsyncOnceGuard } from '@core/concurrency/AsyncOnce.ts';
import { createDirectoryListingTaskObserver } from '@core/fileexplorerbrowser/directoryListingTask.ts';
import { consumeRouteQuery, STUDIO_DEEP_LINK_QUERY_KEYS } from '@core/routeregistry/reconstruction.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { createAbortSignalScope } from '@core/errors/abort.ts';
import { i18n } from '@core/i18n/index.ts';
import type { ModalDefinition } from '@core/modals/modalPresenter.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import type { StudioCreationsChange } from '@core/realtime/eventcontracts/studioCreationContracts.ts';
import { createWebSocketContractBinding, subscribeManagedWebSocketContracts, type WebSocketContractBindingOptions } from '@core/realtime/websocketBatchSubscription.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { getWebSocketClient } from '@core/websocketclient/service.ts';
import { requireTaskOperationsApi } from '@core/tasks/serviceAccess.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import { isStudioResultId } from '@pages/studio/state/resultsSession.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';
import type { BasePageDependencies } from '@core/routing/pages/pagetypes/public.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { resolveInitialViewMode } from '@core/uiprimitives/viewmode/public.ts';
import { StaticBasePage, type RenderContext } from '@core/StaticBasePage.ts';
import { PromptsPickerModalController } from '@features/prompts/public.ts';
import type { CatalogStore } from '@features/catalog/public.ts';
import { isStudioActionId, STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { HISTORY_LAYOUT_STORAGE_KEY } from '@pages/studio/controllers/HistoryController.ts';
import { StudioEventController } from '@pages/studio/controllers/StudioEventController.ts';
import { StudioPageController } from '@pages/studio/controllers/StudioPageController.ts';
import { optionalStudioChild, requireStudioUi, studioRef } from '@pages/studio/dom.ts';
import { createStudioPageHost } from '@pages/studio/services/pageHostComposition.ts';
import { studioAttachmentDefinition } from '@pages/studio/modals/attachmentModal.ts';
import { studioConfigurationDefinition } from '@pages/studio/modals/configurationModal.ts';
import { studioJobDetailsDefinition } from '@pages/studio/modals/jobDetailsDomain.ts';
import { studioMaskDefinition } from '@pages/studio/modals/maskModal.ts';
import { lastStudioModel, loadStudioPreferences, resolveInitialStudioMode } from '@pages/studio/state/preferencesState.ts';
import { StudioMutationReceipts } from '@pages/studio/state/mutationReceiptsState.ts';
import type { StudioDeepLink } from '@pages/studio/controllers/DeepLinkController.ts';
import { StudioSession, studioSessionOwner } from '@pages/studio/state/studioSession.ts';
import { renderStudioPageView } from '@pages/studio/view.ts';

export const PAGE_ID = 'studio';

interface StudioPageDependencies {
    readonly session: StudioSession;
    readonly catalogStore: CatalogStore;
}

interface StudioMount {
    readonly host: StudioPageHost;
    readonly listenerSignal: AbortSignal;
    readonly controller: StudioPageController;
    readonly events: StudioEventController;
    readonly live: AsyncOnceGuard<void>;
    reconcileTasks: (() => void) | null;
}

class StudioPage extends StaticBasePage {
    readonly #dependencies: StudioPageDependencies;
    #state: StudioSessionState | null = null;
    #mount: StudioMount | null = null;

    constructor(dependencies: StudioPageDependencies, basePageDependencies: BasePageDependencies) {
        super(PAGE_ID, { dependencies: basePageDependencies });
        this.#dependencies = dependencies;
    }

    override getRequiredResources(): string[] {
        return [];
    }

    #session(): StudioSessionState {
        const owner = studioSessionOwner(this.dependencies.auth.getCurrentUser());
        const { storage } = this.dependencies;
        const loaded = loadStudioPreferences(storage);
        const state = this.#dependencies.session.state(
            owner,
            () => (resolveInitialViewMode({ storageKey: HISTORY_LAYOUT_STORAGE_KEY, allowedModes: ['list', 'cards'], fallback: 'list' }) === 'cards' ? 'cards' : 'list'),
            () => resolveInitialStudioMode(storage, loaded.preferences),
            loaded.preferences,
            lastStudioModel(storage)
        );
        state.preferences = loaded.preferences;
        state.preferencesCorrupt = loaded.corrupt;
        this.#state = state;
        return state;
    }

    override async renderView(_context: RenderContext): Promise<TrustedHtml> {
        const state = this.#session();
        return renderStudioPageView({ mode: state.mode, view: state.view, query: state.history.query, imageBackdrop: state.preferences.imageBackdrop, composerRecovery: this.#dependencies.session.composerRecovery });
    }

    override async setupPage(_parameters: JsonObject | null = null, context: { signal?: AbortSignal } = {}): Promise<void> {
        if (context.signal?.aborted || this.#mount !== null) return;
        const state = this.#state ?? this.#session();
        const ui = requireStudioUi(this.pageDom);
        const listenerSignal = this.pageLifecycle.beginListeners();
        const scope = createAbortSignalScope([listenerSignal, this.#dependencies.session.signal]);
        const live = new AsyncOnceGuard<void>();
        const disposers: (() => void)[] = [scope.cleanup, () => live.dispose()];
        this.pageResources.track(() => {
            if (this.#mount?.listenerSignal === listenerSignal) this.#mount = null;
            this.#state = null;
            const failures: Error[] = [];
            if (this.pageLifecycle.listenersController?.signal === listenerSignal) runCleanupStepCollectingFailure(() => this.pageLifecycle.abortListeners('studio-cleanup'), failures);
            for (const dispose of disposers.splice(0)) runCleanupStepCollectingFailure(dispose, failures);
            throwCollectedCleanupFailures(failures);
        });
        const host = createStudioPageHost({
            state,
            ui,
            api: this.dependencies.api,
            owner: this.dependencies.mountScope,
            signal: scope.signal,
            feedback: this.feedback,
            storage: this.dependencies.storage,
            lifecycle: this.pageLifecycle,
            resources: this.pageResources,
            navigate: (route, parameters) => this.services.navigate(route, parameters)
        });
        this.#dependencies.session.protectComposer(host.documentRef.defaultView);
        const receipts = new StudioMutationReceipts(this.dependencies.storage.optionalRecords, studioSessionOwner(this.dependencies.auth.getCurrentUser()), host.isCurrent, this.#dependencies.session.pendingMutations);
        let reportedStorageFailure = false;
        const persistResults = (): void => {
            if (this.#dependencies.session.saveResults(state, host.isCurrent)) reportedStorageFailure = false;
            else if (!reportedStorageFailure) {
                reportedStorageFailure = true;
                host.feedback.warning(i18n.t('studio.results.storageUnavailable'));
            }
        };
        const controller = new StudioPageController(host, { receipts, catalogStore: this.#dependencies.catalogStore, media: this.#dependencies.session.media, persistResults, canSubmit: () => host.canMutate() && state.access.submit, trackTranslation: (taskId) => this.streaming.runtime().tasks.trackAcceptedTask(taskId) });
        disposers.push(() => controller.dispose());
        const prompts = new PromptsPickerModalController({
            owner: host.owner,
            feedback: this.feedback,
            promptsApi: this.dependencies.api.webui.prompts,
            getDocument: () => host.documentRef,
            getCachedIcon: getIconSync,
            requireStreamManager: () => this.streaming.runtime(),
            onSelect: (content) => controller.input.insertSavedPrompt(content),
            openLibrary: windowIdentity.isDetachedContext() ? null : () => this.dependencies.router.navigate('prompts')
        });
        disposers.push(() => prompts.dispose());
        const events = new StudioEventController(
            controller,
            () => host.run('StudioSavedPrompts', () => prompts.open()),
            createDirectoryListingTaskObserver(async () => await this.streaming.ensureRuntime())
        );
        disposers.push(() => events.configuration.dispose());
        this.#mount = { host, listenerSignal, controller, events, live, reconcileTasks: null };
        controller.renderShell();
        controller.activate();
    }

    bindPageEvents(): void {
        const { host, events, listenerSignal: signal } = this.#requireMount();
        bindPageActionDispatcher({
            root: host.ui.section,
            signal,
            label: 'StudioPage',
            isAction: isStudioActionId,
            events: {
                click: {
                    mouseButton: 'primary',
                    preventDefault: 'never',
                    onAction: ({ event, action, actionElement }) => {
                        if (action !== STUDIO_ACTIONS.recoverComposer) events.handleAction(action, actionElement, event);
                        else if (this.#dependencies.session.recoverComposer(host.state, host.canMutate)) {
                            const notice = studioRef(host.ui.section, 'composer-recovery');
                            if (notice !== null) removeWithPresence(notice);
                            optionalStudioChild(host.ui.section, `#studio-mode-${host.state.mode}`, HTMLElement)?.focus({ preventScroll: true });
                        } else host.feedback.warning(i18n.t('studio.composer.recoveryUnavailable'));
                    }
                }
            }
        });
        bindHoldGesture<typeof STUDIO_ACTIONS.configuration>({
            root: host.ui.section,
            signal,
            isAction: (value): value is typeof STUDIO_ACTIONS.configuration => value === STUDIO_ACTIONS.configuration,
            resolveAction: () => ({ isEligible: host.isCurrent, activate: () => (events.configuration.open('presets'), {}) })
        });
        events.bindInputs(signal);
    }

    override async startLiveUpdates(parameters: JsonObject | null = null, context: { signal?: AbortSignal; setStage?(stage: string): void } = {}): Promise<void> {
        const mount = this.#requireMount();
        if (context.signal?.aborted || !mount.host.isCurrent()) return;
        await mount.live.run(async () => this.#subscribe(mount));
        if (!context.signal?.aborted && mount.host.isCurrent()) await super.startLiveUpdates(parameters, context);
    }

    #subscribe(mount: StudioMount): void {
        const { controller, host } = mount;
        const operations = requireTaskOperationsApi();
        const taskEvents = new AsyncOnceGuard<void>();
        const attachTaskEvents = (): void =>
            host.run('StudioTaskEvents', async () => {
                await taskEvents.run(async () => {
                    const unsubscribe = await this.streaming.subscribeOperations((event) => controller.jobs.onOperation(event), { track: false });
                    if (host.isCurrent()) this.pageResources.track(unsubscribe);
                    else unsubscribe();
                });
            });
        let discovering = false;
        let discoveryRequested = false;
        mount.reconcileTasks = () => {
            if (!host.isCurrent()) return;
            discoveryRequested = true;
            if (discovering) return;
            attachTaskEvents();
            discovering = true;
            host.run('StudioActiveTasks', async (signal) => {
                try {
                    do {
                        discoveryRequested = false;
                        await operations.reconcileOperations();
                        if (signal.aborted || !host.isCurrent()) return;
                        for (const { id } of operations.getOperations()) {
                            if (isStudioResultId(id) && controller.jobs.byTask(id) === null) controller.jobs.refresh(id);
                        }
                    } while (discoveryRequested);
                } finally {
                    discovering = false;
                }
            });
        };
        const { connected, workspaceChanged } = studioWorkspaceConnectionHandlers(this.dependencies.auth.getCurrentUser(), this.dependencies.api.webui.users.current, mount, () => this.#reconnect(mount));
        const unsubscribe = subscribeManagedWebSocketContracts({
            label: 'StudioJobs',
            signal: host.signal(),
            events: [
                createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.connected, handler: connected }),
                createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.disconnected, handler: () => controller.jobs.inferenceProgress.disconnect() }),
                createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.userWorkspaceChanged, handler: workspaceChanged }),
                createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.model.databaseChanged, handler: () => controller.reloadCatalog() }),
                createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.studio.creationsChanged, ...this.#creationInvalidationHandlers(mount) }),
                createWebSocketContractBinding({
                    contract: WEBSOCKET_EVENT_CONTRACTS.task.progress,
                    handler: ({ taskId, studioInferenceProgress }) => {
                        if (taskId !== null && studioInferenceProgress !== null) controller.jobs.inferenceProgress.receive(controller.jobs.byTask(taskId), studioInferenceProgress);
                    }
                })
            ]
        });
        if (!getWebSocketClient().isConnected()) controller.jobs.inferenceProgress.disconnect();
        try {
            this.pageResources.track(
                this.#dependencies.catalogStore.subscribe(() => {
                    if (host.isCurrent()) controller.environmentChanged();
                })
            );
        } catch (error) {
            const failures = [ensureError(error)];
            runCleanupStepCollectingFailure(unsubscribe, failures);
            throwCollectedCleanupFailures(failures);
        }
        this.pageResources.track(unsubscribe);
        this.pageResources.track(() => taskEvents.dispose());
        controller.history.refreshIfStale();
        attachTaskEvents();
    }

    #reconnect(mount: StudioMount): void {
        const { controller, host } = mount;
        if (!host.isCurrent()) return;
        if (controller.reconnect()) mount.reconcileTasks?.();
        else controller.history.reload();
    }

    #creationInvalidationHandlers(mount: StudioMount): Pick<WebSocketContractBindingOptions<StudioCreationsChange>, 'handler' | 'onInvalidPayload'> {
        const { controller, host } = mount;
        const invalidations = new Set<string>();
        let lastResyncAt: number | null = null;
        return {
            handler: (change) => {
                if (!host.isCurrent() || change.userId !== this.dependencies.auth.getCurrentUser()?.id || invalidations.has(change.eventId)) return;
                invalidations.add(change.eventId);
                const oldest = invalidations.values().next().value;
                if (invalidations.size > 128 && oldest !== undefined) invalidations.delete(oldest);
                controller.deletion.invalidated(change.taskIds);
                controller.history.reload();
            },
            onInvalidPayload: (error) => {
                const now = Date.now();
                if (!host.isCurrent() || (lastResyncAt !== null && now - lastResyncAt < 5000)) return;
                lastResyncAt = now;
                errorHandler.warn('StudioJobs', 'Studio job invalidation was malformed; resynchronizing', error);
                host.setTimer(() => {
                    if (!host.isCurrent()) return;
                    controller.reconcile();
                    mount.reconcileTasks?.();
                }, 250);
            }
        };
    }

    override async afterPageReveal(context: { signal?: AbortSignal } = {}): Promise<void> {
        await super.afterPageReveal(context);
        const mount = this.#mount;
        if (context.signal?.aborted || !mount?.host.isCurrent()) return;
        const { controller, events } = mount;
        controller.afterPageReveal();
        if (getWebSocketClient().isConnected()) mount.reconcileTasks?.();
        const routing = this.dependencies.mountScope.routing;
        const { task, output, intent, image } = routing.getRouteParameters();
        const link: StudioDeepLink | null = task !== undefined ? { type: 'output', task, output, intent } : image !== undefined ? { type: 'image', path: image } : null;
        if (link === null) return;
        consumeRouteQuery(routing, STUDIO_DEEP_LINK_QUERY_KEYS);
        events.deepLinks.open(link);
    }

    protected override beforePageRefreshCleanup(): void {
        this.pageLifecycle.abortListeners('refresh');
    }

    override async onDestroy(): Promise<void> {
        this.pageLifecycle.abortListeners('studio-destroy');
    }

    #requireMount(): StudioMount {
        if (this.#mount === null) throw new Error('Studio page runtime is not initialized');
        return this.#mount;
    }
}

const STUDIO_MODAL_DEFINITIONS: readonly ModalDefinition[] = Object.freeze([studioAttachmentDefinition, studioConfigurationDefinition, studioJobDetailsDefinition, studioMaskDefinition]);

export { STUDIO_MODAL_DEFINITIONS, StudioPage, StudioSession, studioSessionOwner };
