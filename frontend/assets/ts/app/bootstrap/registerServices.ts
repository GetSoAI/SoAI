/* SoAI - Application service construction and registration [frontend/assets/ts/app/bootstrap/registerServices.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { initializeDesktopDelivery } from '@core/notifications/desktopDelivery.ts';
import { bindNotificationCenterWebSocketToasts } from '@features/notifications/notificationCenterWebSocketToasts.ts';
import { ScreenWakeLock } from '@core/environment/screenWakeLock.ts';
import { observeActiveWork } from '@app/bootstrap/stages/activeWork.ts';
import { createBootstrapDisplayServices } from '@app/bootstrap/serviceconstruction/display.ts';
import visualizationWorkerUrl from '@app/entrypoints/visualization/visualizationWorker.ts?worker&url';
import { registerCoreBootstrapServices } from '@app/bootstrap/serviceconstruction/coreRegistrations.ts';
import { createBootstrapPagePaneControls } from '@app/bootstrap/serviceconstruction/pagePaneControls.ts';
import { registerFeatureBootstrapServices } from '@app/bootstrap/serviceconstruction/featureRegistrations.ts';
import { createBootstrapFoundationServices } from '@app/bootstrap/serviceconstruction/foundation.ts';
import { createBootstrapInteractiveFeatures } from '@app/bootstrap/serviceconstruction/interactiveFeatures.ts';
import { requireFrontendEditionComposition } from '@app/edition/frontendEditionComposition.ts';
import { createModalStorageService, createRouterStateService, createStorageApiService, createStorageStateService, createStreamAuthService, createStreamStateService } from '@app/bootstrap/serviceconstruction/serviceAdapters.ts';
import { getAppModalDefinitions } from '@app/bootstrap/modalDefinitions.ts';
import { CHAT_MEMORY_PROFILE_FIRST_RUN_REGISTRATION } from '@features/chat/public.ts';
import { AuthManager } from '@core/auth/public.ts';
import { configureAuthenticatedSessionPresentation } from '@app/bootstrap/stages/sessionServices.ts';
import { createDashboardIntroDriverPresenceState, createDashboardIntroFirstRunRegistration } from '@features/firstrunmodals/public.ts';
import { createFirstRunModalsService } from '@features/firstrunmodals/service.ts';
import { createConnectionState } from '@core/connectionstate/service.ts';
import { createConnectionStatus } from '@core/connectionstatus/public.ts';
import { dom } from '@core/dom/dom.ts';
import { loadingState } from '@core/loadingState.ts';
import { ErrorBoundary } from '@core/ErrorBoundary.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { getAbortControllerCtor } from '@core/environment/public.ts';
import { resetApiNotificationBridge, setApiNotificationBridge } from '@core/api/notificationBridge.ts';
import type { APIErrorMetadataValue } from '@core/apiError.ts';
import { bindExternalLinks } from '@core/ui/modals/dialogs/externalLinkNavigation.ts';
import { createModalPresenterService } from '@core/modals/modalPresenter.ts';
import { OperationErrorNotifier, notifyHandledOperationError } from '@core/operationErrorNotifier.ts';
import { PageOutlet } from '@core/pageoutlet/public.ts';
import { PagePaneService } from '@core/pagepanes/service.ts';
import { reportPagePanePersistenceStatus } from '@core/pagepanes/notifications.ts';
import { createRealtimeService } from '@core/realtime/public.ts';
import { StreamManager } from '@core/realtime/streammanager/StreamManager.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { Router } from '@core/routing/router/Router.ts';
import { registerService } from '@core/serviceRegistration.ts';
import { createSoaiOsCapabilities } from '@core/soaiOsCapabilities.ts';
import { createStorageService } from '@core/storage/StorageService.ts';
import { createPresenceRuntime } from '@core/animations/presence/public.ts';
import { createSecretInputToggleService } from '@core/ui/secretInput.ts';
import { createSearchFieldActionService } from '@core/ui/searchField.ts';
import { createDisabledInteractionService } from '@core/ui/controls/disabledInteraction.ts';
import { createPointerFocusService } from '@core/ui/controls/pointerFocus.ts';
import { bindRangeThumbDrag } from '@core/ui/controls/rangeThumbDrag.ts';
import { bindPressMotion } from '@core/animations/pressMotion.ts';
import { createSegmentedControlDragRuntime } from '@core/ui/controls/segmentedcontrol/dragRuntime.ts';
import { createToggleSwitchDragRuntime } from '@core/ui/controls/toggleswitch/dragRuntime.ts';
import { createTabsOverflowRuntime } from '@core/ui/controls/tabs/overflowRuntime.ts';
import { createTooltipService } from '@core/ui/tooltips/public.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';
import { initializeSoundEffectsUnlock } from '@core/ui/sound/engine.ts';
import { PLUGINS_INTRO_FIRST_RUN_REGISTRATION } from '@features/plugins/public.ts';
import type { LanguageService } from '@core/routing/pages/pagetypes/public.ts';
import { ClientDataHub } from '@core/data/ClientDataHub.ts';
import { COLLECTION_CHANNEL_CATALOG } from '@core/data/clientdatahub/channelCatalog.ts';
import { createCatalogStore } from '@features/catalog/state.ts';
import { createSpeechSetupService } from '@core/speechsetup/catalog.ts';
import type { CleanupStack } from '@core/lifecycle/cleanupStack.ts';
import { runCleanup } from '@core/lifecycle/cleanup.ts';

export function registerAllServices(languageService: LanguageService, bootstrapResources: Pick<CleanupStack, 'add'>): void {
    initializeSoundEffectsUnlock();

    const foundation = createBootstrapFoundationServices();
    registerService('core.apiClient', foundation.apiClient, {
        moduleId: 'core.apiClient',
        initialized: true
    });
    registerService('core.state', foundation.stateManager, {
        moduleId: 'core.state'
    });

    const displayServices = createBootstrapDisplayServices();

    registerService('core.maintenanceCoordinator', foundation.maintenanceCoordinator);
    registerService('core.branding', foundation.branding);
    bootstrapResources.add(() =>
        runCleanup(
            () => foundation.branding.dispose(),
            (error) => errorHandler.warn('Bootstrap', 'Logo resource disposal failed', error)
        )
    );
    const tooltipService = createTooltipService();
    registerService('core.tooltipService', tooltipService);
    const secretInputToggleService = createSecretInputToggleService({ documentRef: dom.getDocument() });
    secretInputToggleService.initialize();
    registerService('core.secretInputToggle', secretInputToggleService, {
        moduleId: 'core.secretInputToggle',
        initialized: true
    });
    const searchFieldActionService = createSearchFieldActionService(dom.getDocument());
    searchFieldActionService.initialize();
    registerService('core.searchFieldActions', searchFieldActionService, {
        moduleId: 'core.searchFieldActions',
        initialized: true
    });
    const disabledInteractionService = createDisabledInteractionService(dom.getDocument());
    bootstrapResources.add(() => disabledInteractionService.destroy());
    disabledInteractionService.initialize();
    registerService('core.disabledInteraction', disabledInteractionService, {
        moduleId: 'core.disabledInteraction',
        initialized: true
    });
    const pointerFocusService = createPointerFocusService(dom.getDocument());
    bootstrapResources.add(() => pointerFocusService.destroy());
    pointerFocusService.initialize();
    registerService('core.pointerFocus', pointerFocusService, {
        moduleId: 'core.pointerFocus',
        initialized: true
    });
    bootstrapResources.add(bindRangeThumbDrag(dom.getDocument()));
    bootstrapResources.add(bindPressMotion(dom.getDocument()));
    const toggleSwitchDragService = createToggleSwitchDragRuntime(dom.getDocument());
    bootstrapResources.add(() => toggleSwitchDragService.destroy());
    toggleSwitchDragService.initialize();
    registerService('core.toggleSwitchDrag', toggleSwitchDragService, {
        moduleId: 'core.toggleSwitchDrag',
        initialized: true
    });
    const segmentedControlDragService = createSegmentedControlDragRuntime(dom.getDocument());
    bootstrapResources.add(() => segmentedControlDragService.destroy());
    segmentedControlDragService.initialize();
    registerService('core.segmentedControlDrag', segmentedControlDragService, {
        moduleId: 'core.segmentedControlDrag',
        initialized: true
    });
    const presenceMotionService = createPresenceRuntime(dom.getDocument());
    presenceMotionService.initialize();
    registerService('core.presenceMotion', presenceMotionService, {
        moduleId: 'core.presenceMotion',
        initialized: true
    });
    bootstrapResources.add(() => presenceMotionService.dispose());
    const tabsOverflowService = createTabsOverflowRuntime(dom.getDocument());
    bootstrapResources.add(() => tabsOverflowService.dispose());
    tabsOverflowService.initialize();
    registerService('core.tabsOverflow', tabsOverflowService, {
        moduleId: 'core.tabsOverflow',
        initialized: true
    });

    setApiNotificationBridge({
        showNotification: (message: string, type: 'success' | 'error' | 'warning' | 'danger' | 'info', durationMs: number) => showNotification(message, type, durationMs),
        notifyHandledOperationError: (error: APIErrorMetadataValue) => notifyHandledOperationError(error)
    });

    bootstrapResources.add(() => resetApiNotificationBridge());

    const authManager = new AuthManager();
    const storageBootstrap = new (getAbortControllerCtor())();
    bootstrapResources.add(() => storageBootstrap.abort());
    const storage = createStorageService({
        bootstrapSignal: storageBootstrap.signal,
        readAuthEpoch: () => authManager.authEpoch,
        apiClient: createStorageApiService(foundation.apiClient),
        stateManager: createStorageStateService(foundation.stateManager)
    });
    const connectionState = createConnectionState({ storage });

    registerService('core.auth', authManager, {
        moduleId: 'core.auth'
    });
    const soaiOsCapabilities = createSoaiOsCapabilities({
        api: foundation.apiClient,
        auth: authManager
    });
    const connectionStatus = createConnectionStatus();
    registerService('core.connectionStatus', connectionStatus, {
        moduleId: 'core.connectionStatus'
    });
    const realtime = createRealtimeService();
    const streamManager = new StreamManager({
        apiClient: foundation.apiClient,
        state: createStreamStateService(foundation.stateManager),
        auth: createStreamAuthService(authManager),
        connectionState
    });
    bootstrapResources.add(() => streamManager.dispose());
    const clientDataHub = new ClientDataHub({
        definitions: COLLECTION_CHANNEL_CATALOG,
        subscribeResourceState: (resource, listener) => streamManager.subscriptions.subscribeResourceState(resource, listener),
        ensureResourceReady: async (resource) => streamManager.resources.ensureResourceStarted(resource),
        refreshResource: async (resource) => streamManager.resources.refresh(resource, { allowDiscovery: true, throwOnError: true })
    });
    bootstrapResources.add(() => clientDataHub.dispose());
    const catalogStore = createCatalogStore(clientDataHub, streamManager.tasks);
    const speechSetup = createSpeechSetupService(clientDataHub, catalogStore);
    registerService('core.speechSetup', speechSetup, { initialized: true });
    const dashboardIntroDriverPresence = createDashboardIntroDriverPresenceState();
    const dashboardIntroProduct = requireFrontendEditionComposition().createDashboardIntro(foundation.apiClient.os, soaiOsCapabilities);
    const dashboardIntroFirstRunRegistration = createDashboardIntroFirstRunRegistration({
        driverPresence: dashboardIntroDriverPresence,
        product: dashboardIntroProduct
    });
    const modalDefinitions = getAppModalDefinitions({ storage, apiClient: foundation.apiClient, dashboardIntroDriverPresence, dashboardIntroProduct, streamManager: streamManager.resources });
    const modalPresenter = createModalPresenterService({ storage: createModalStorageService(storage), definitions: modalDefinitions, bindSession: bindExternalLinks });
    const pagePanes = new PagePaneService();
    const router = new Router({
        pagePanes,
        dom,
        storage,
        auth: authManager,
        api: foundation.apiClient,
        streamManager: streamManager.resources,
        state: createRouterStateService(foundation.stateManager),
        ResourceTracker,
        errorHandler,
        PageOutlet,
        spinnerWorkerUrl: visualizationWorkerUrl,
        ErrorBoundary,
        modalPresenter,
        componentRegistry: foundation.componentRegistry.components,
        pageRegistry: foundation.pageRegistry,
        getSidebarService: () => displayServices.sidebarComponent
    });
    bootstrapResources.add(() =>
        runCleanup(
            () => router.resources.cleanup({ requireComplete: true }),
            (error) => errorHandler.warn('Bootstrap', 'Router resource cleanup failed during rollback', error)
        )
    );
    pagePanes.persistence.configure({
        storage: storage.optionalRecords,
        readIdentity: () => {
            const identity = storage.getAuthenticatedIdentity();
            return authManager.isAuthenticated && identity ? { accountId: identity.userId, windowId: identity.windowId, authEpoch: identity.authEpoch, edition: requireFrontendEditionComposition().edition } : null;
        },
        parseRoute: (path) => router.parseRoute(path),
        reportStatus: reportPagePanePersistenceStatus
    });
    const operationErrorNotifier = new OperationErrorNotifier(streamManager.tasks);
    const pagePaneControls = createBootstrapPagePaneControls({ workspace: pagePanes, router, auth: authManager, presenter: modalPresenter });
    bootstrapResources.add(() =>
        runCleanup(
            () => pagePaneControls.dispose(),
            (error) => errorHandler.warn('Bootstrap', 'Pane control cleanup failed during rollback', error)
        )
    );
    const firstRunModals = createFirstRunModalsService({
        modalPresenter,
        storage,
        registrations: [CHAT_MEMORY_PROFILE_FIRST_RUN_REGISTRATION, dashboardIntroFirstRunRegistration, PLUGINS_INTRO_FIRST_RUN_REGISTRATION]
    });
    registerCoreBootstrapServices({
        foundation,
        displayServices,
        storage,
        connectionState,
        soaiOsCapabilities,
        realtime,
        streamManager,
        router,
        operationErrorNotifier,
        pagePanes,
        pagePaneControls,
        modalPresenter,
        clientDataHub,
        catalogStore
    });
    pagePaneControls.initialize();
    const interactiveFeatures = createBootstrapInteractiveFeatures({
        clientDataHub,
        apiClient: foundation.apiClient,
        storage,
        router,
        authManager,
        connectionStatus,
        maintenanceCoordinator: foundation.maintenanceCoordinator,
        modalPresenter,
        mainStatusMonitor: foundation.mainStatusMonitor,
        componentRegistry: foundation.componentRegistry,
        header: displayServices.header,
        sidebarComponent: displayServices.sidebarComponent,
        overlay: displayServices.overlay,
        countdownOverlay: displayServices.countdownOverlay
    });
    const screenWakeLock = new ScreenWakeLock();
    configureAuthenticatedSessionPresentation({
        initializeBrowserPreferences: storage.browserPreferences.initialize,
        observeWork: (signal) => {
            observeActiveWork(signal, storage, streamManager.tasks, interactiveFeatures.chatStreamService, screenWakeLock);
            initializeDesktopDelivery(signal, storage, streamManager.tasks);
            signal.addEventListener('abort', bindNotificationCenterWebSocketToasts('session'), { once: true });
        },
        resources: streamManager.resources,
        catalog: catalogStore,
        updateBackendBadge: (available) => displayServices.sidebarComponent.setPluginBackendUpdateAvailable(available),
        notifyOffline: (message) => {
            showNotification(message, 'error', 6000);
        }
    });
    registerFeatureBootstrapServices({
        basePageDependencies: {
            api: foundation.apiClient,
            auth: authManager,
            dom,
            languageService,
            loadingState,
            stateManager: foundation.stateManager,
            storage
        },
        interactiveFeatures,
        displayServices,
        firstRunModals,
        storage,
        catalogStore
    });
}
