/* SoAI - Dashboard page runtime manager [frontend/assets/ts/pages/dashboard/adapters/DashboardRuntimeManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { hasWebuiAction } from '@core/access/webuiPermissions.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { getLogValidation } from '@core/logvalidation/public.ts';
import { ElementResizeRedrawWatcher } from '@core/layout/elementResizeRedraw.ts';
import { getDocument, getWindow } from '@core/environment/public.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { createRequestDistributionViewState } from '@core/models/requestDistributionRendering.ts';
import { MovableLayoutEditController } from '@core/routing/pages/movablesections/layoutEditController.ts';
import { MovableSectionLayout } from '@core/routing/pages/movablesections/service.ts';
import type { ElementOptions } from '@core/dom/dom.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { requestWebSocketSnapshotPayload } from '@core/websocketclient/snapshotPayload.ts';
import type { HardwareData, HardwareSnapshot } from '@features/hardware/public.ts';
import type { DashboardHost, DashboardRuntime, DashboardRuntimeDependencies, StatusManagerContract } from '@pages/dashboard/contracts/contracts.ts';
import { buildChatActionRoute, buildChatConversationRoute } from '@core/chat/chatRoutes.ts';
import { createDashboardBlueprints, type DashboardBlueprint, type DashboardBlueprintId } from '@pages/dashboard/controllers/dashboardBlueprints.ts';
import { DashboardClockController } from '@pages/dashboard/controllers/dashboardClockWidget.ts';
import { createDashboardCollectionsRenderers } from '@pages/dashboard/controllers/dashboardCollectionsSection.ts';
import { DashboardHardwareSectionsController } from '@pages/dashboard/controllers/dashboardHardwareSectionsController.ts';
import { DashboardImageCardController } from '@pages/dashboard/controllers/dashboardImageCardController.ts';
import { DashboardMemoController } from '@pages/dashboard/controllers/dashboardMemoController.ts';
import { createDashboardQuickActionsSectionRenderer } from '@pages/dashboard/controllers/dashboardQuickActionsWidget.ts';
import { DashboardRecentChatsController } from '@pages/dashboard/controllers/dashboardRecentChatsWidget.ts';
import { DashboardThroughputController } from '@pages/dashboard/controllers/dashboardThroughputWidget.ts';
import type { DashboardLiveDataContext, DashboardLiveDataKey } from '@pages/dashboard/controllers/dashboardLiveData.ts';
import { createDashboardRequestsSectionRenderer, syncDashboardRequestDistributionSourceToggle, type DashboardRequestsRenderOptions } from '@pages/dashboard/controllers/dashboardRequestsSection.ts';
import { createDashboardStatusSectionRenderer } from '@pages/dashboard/controllers/dashboardStatusSection.ts';
import { createDashboardSectionRenderQueue } from '@pages/dashboard/controllers/effects.ts';
import { createDashboardActionHandlers } from '@pages/dashboard/controllers/events.ts';
import { createDashboardMovableLayoutConfig } from '@pages/dashboard/rendering/layout/service.ts';
import { renderDashboardSection, resolveDashboardStatusManager } from '@pages/dashboard/services/service.ts';
import { DashboardStatusActivitySession } from '@pages/dashboard/services/statusActivitySession.ts';
import { createInitialDashboardState } from '@pages/dashboard/state/dashboardStateModel.ts';
import { DashboardLogs } from '@pages/dashboard/widgets/logs/index.ts';

const createDashboardHost = (dependencies: DashboardRuntimeDependencies['host']): DashboardHost => {
    return {
        notify: (message: string, level: 'error' | 'success' | 'info' | 'warning'): void => dependencies.notify(message, level),
        createElement: (tag: string, attrs?: ElementOptions, text?: string): Element => dependencies.createElement(tag, attrs, text),
        replaceElementContent: (target: Element, content: string | TrustedHtml | DocumentFragment | HTMLElement, options?: { escape?: boolean }): void => dependencies.replaceElementContent(target, content, options),
        flushDOMUpdates: (): void => dependencies.flushDOMUpdates(),
        optionalUI: (selector: string, context?: Element | null): Element | null => dependencies.optionalUI(selector, context ?? undefined),
        requireUI: (selector: string, context?: Element | null): Element => dependencies.requireUI(selector, context ?? undefined),
        optionalHTMLElement: (selector: string, context?: Element | null): HTMLElement | null => dependencies.optionalHTMLElement(selector, context ?? undefined),
        requireHTMLElement: (selector: string, context?: Element | null): HTMLElement => dependencies.requireHTMLElement(selector, context ?? undefined),
        sanitizeText: (value: string): string => dependencies.sanitizeText(value),
        getStyleProp: (name: string): string | null => dependencies.getStyleProp(name)
    };
};

const createDashboardRuntime = (dependencies: DashboardRuntimeDependencies, owner: PresentationOwner): DashboardRuntime => {
    const host = createDashboardHost(dependencies.host);
    const liveDataContext: DashboardLiveDataContext = {
        state: createInitialDashboardState(),
        rawHardwareSnapshot: null,
        dataReceived: new Set<DashboardLiveDataKey>(),
        sectionDataFingerprints: new Map()
    };
    const sectionRenderQueue = createDashboardSectionRenderQueue({
        renderSection: async (sectionId): Promise<void> => {
            if (!layout.isSectionVisible(sectionId)) return;
            await renderDashboardSection(dependencies.state.getBlueprints(), sectionId);
        },
        isDestroyed: (): boolean => dependencies.state.isDestroyed()
    });
    const productSection =
        dependencies.edition?.createSection({
            host,
            isDestroyed: (): boolean => dependencies.state.isDestroyed()
        }) ?? null;
    const requestDistributionViewState = createRequestDistributionViewState({
        includeApiKeys: dependencies.isAdmin(),
        page: 'dashboard',
        storage: dependencies.genericStorage
    });
    const requestDistributionChartSizeWatcher = new ElementResizeRedrawWatcher();
    let apiKeyUsagePermissionRequest: Promise<boolean> | null = null;
    const requestApiKeyUsagePermission = (): Promise<boolean> => {
        apiKeyUsagePermissionRequest ??= dependencies.isAdmin() ? hasWebuiAction('OPENAI_API_ADMIN') : Promise.resolve(false);
        return apiKeyUsagePermissionRequest;
    };
    let apiKeyUsageSnapshot: JsonValue | null = null;
    let apiKeyUsageSnapshotLoaded = false;
    let apiKeyUsageSnapshotRequest: Promise<void> | null = null;
    const sectionHasData = (key: DashboardLiveDataKey): boolean => liveDataContext.dataReceived.has(key);
    const statusManager = (): StatusManagerContract | null => resolveDashboardStatusManager({ status: dependencies.state.getCurrentStatus() });
    const statusValueSizeWatcher = new ElementResizeRedrawWatcher();
    const refreshStatusFitting = (): void => {
        if (dependencies.state.isDestroyed() || !host.optionalUI('dashboard-status-content')) return;
        renderStatusSection();
        statusValueSizeWatcher.refresh();
    };
    dependencies.on(getWindow(), INTERFACE_SCALE_CHANGED_EVENT, refreshStatusFitting);
    dependencies.on(getWindow(), 'soai:localization:changed', refreshStatusFitting);
    dependencies.on(getWindow(), 'themeChanged', refreshStatusFitting);
    const fonts = getDocument().fonts;
    if (fonts) dependencies.on(fonts, 'loadingdone', refreshStatusFitting);
    const statusActivity = new DashboardStatusActivitySession({
        requestRender: (): void => sectionRenderQueue.queueSectionRender('status'),
        isDestroyed: (): boolean => dependencies.state.isDestroyed(),
        logDebug: (message: string, detail?: Error): void => dependencies.logDebug(message, detail)
    });
    const renderStatusSection = createDashboardStatusSectionRenderer({
        host,
        sizeWatcher: statusValueSizeWatcher,
        activity: statusActivity,
        getMetrics: (): JsonValue => liveDataContext.state.metrics,
        hasData: sectionHasData,
        getPlugins: (): readonly JsonValue[] => liveDataContext.state.plugins,
        getModels: (): readonly JsonValue[] => liveDataContext.state.models
    });
    const renderRequestsSection = (options: DashboardRequestsRenderOptions = {}): void => {
        createDashboardRequestsSectionRenderer({
            host,
            chartSizeWatcher: requestDistributionChartSizeWatcher,
            getMetrics: (): JsonValue => liveDataContext.state.metrics,
            getApiKeyUsage: (): JsonValue | null => apiKeyUsageSnapshot,
            hasApiKeyUsage: (): boolean => apiKeyUsageSnapshotLoaded,
            hasMetrics: (): boolean => sectionHasData('metrics'),
            requestApiKeyUsage: (): void => {
                if (!dependencies.isAdmin() || dependencies.state.isDestroyed() || apiKeyUsageSnapshotRequest) {
                    return;
                }
                apiKeyUsageSnapshotRequest = requestApiKeyUsagePermission()
                    .then((allowed) => (allowed ? requestWebSocketSnapshotPayload('openai_api_keys.usage') : null))
                    .then((snapshot): void => {
                        if (dependencies.state.isDestroyed()) {
                            return;
                        }
                        apiKeyUsageSnapshot = snapshot;
                        apiKeyUsageSnapshotLoaded = true;
                        renderRequestsSection();
                    })
                    .catch((error): void => {
                        if (!dependencies.state.isDestroyed()) {
                            apiKeyUsageSnapshot = null;
                            apiKeyUsageSnapshotLoaded = true;
                            renderRequestsSection();
                        }
                        dependencies.logDebug('Dashboard API key usage snapshot failed', ensureError(error));
                    })
                    .finally((): void => {
                        apiKeyUsageSnapshotRequest = null;
                        apiKeyUsagePermissionRequest = null;
                    });
            },
            viewState: requestDistributionViewState
        })(options);
    };
    const collectionsRenderers = createDashboardCollectionsRenderers({
        host,
        getStatusManager: (): StatusManagerContract | null => statusManager(),
        isDestroyed: (): boolean => dependencies.state.isDestroyed()
    });
    const hardwareSections = new DashboardHardwareSectionsController({
        host,
        state: {
            hasHardware: (): boolean => sectionHasData('hardware'),
            getRawHardwareSnapshot: (): HardwareSnapshot | HardwareData | null => liveDataContext.rawHardwareSnapshot
        },
        isDestroyed: (): boolean => dependencies.state.isDestroyed()
    });
    const imageCard = new DashboardImageCardController({
        host,
        storage: dependencies.imageCardStorage,
        timers: dependencies.timers,
        isDestroyed: (): boolean => dependencies.state.isDestroyed()
    });
    const memo = new DashboardMemoController({
        owner,
        host,
        storage: dependencies.memoStorage,
        isDestroyed: (): boolean => dependencies.state.isDestroyed()
    });
    const clock = new DashboardClockController({
        host,
        timers: dependencies.timers,
        storage: dependencies.genericStorage,
        on: dependencies.on,
        getFirstDayOfWeek: dependencies.getFirstDayOfWeek,
        getClockSecondsEnabled: (): boolean => dependencies.getClockSecondsEnabled(),
        isDestroyed: (): boolean => dependencies.state.isDestroyed()
    });
    const throughput = new DashboardThroughputController({
        host,
        timers: dependencies.timers,
        storage: dependencies.genericStorage,
        getMetrics: (): JsonValue => liveDataContext.state.metrics,
        isDestroyed: (): boolean => dependencies.state.isDestroyed()
    });
    const renderQuickActionsSection = createDashboardQuickActionsSectionRenderer({
        host,
        productActions: dependencies.edition?.quickActions ?? []
    });
    const recentChats = new DashboardRecentChatsController({
        host,
        timers: dependencies.timers,
        listConversations: dependencies.listConversations,
        logDebug: dependencies.logDebug
    });
    const layout = new MovableSectionLayout({
        owner,
        host: dependencies.sectionLayoutHost,
        storage: dependencies.sectionLayoutStorage,
        config: createDashboardMovableLayoutConfig(dependencies.edition)
    });
    const layoutEdit = new MovableLayoutEditController({
        owner,
        layout,
        contextId: 'dashboard.layout',
        isCustomizationDisabled: (): boolean => dependencies.getDashboardLocked()
    });
    const logs = new DashboardLogs({
        host: dependencies.logsHost,
        validator: getLogValidation()
    });
    const actionHandlers = createDashboardActionHandlers({
        onLogFontChange: dependencies.onLogFontChange,
        onImageUploadOpen: dependencies.imageActions.onUploadOpen,
        onImageDelete: dependencies.imageActions.onDelete,
        onImageToggleFit: dependencies.imageActions.onToggleFit,
        onMemoCancel: (): void => memo.cancelEditing(),
        onMemoEdit: (): void => memo.startEditing(),
        onMemoSave: (): void => {
            terminateHandledPromise(memo.requestSave());
        },
        onClockModeCycle: (): void => {
            clock.cycleMode();
        },
        onThroughputMetricCycle: (): void => {
            throughput.cycleMetric();
        },
        onThroughputViewCycle: (): void => {
            throughput.cycleView();
        },
        onRequestDistributionSourceToggle: (): void => {
            requestDistributionViewState.toggleSource();
            syncDashboardRequestDistributionSourceToggle(host, requestDistributionViewState);
            renderRequestsSection({ transition: true, transitionLegend: true });
        },
        onQuickActionNavigate: (pageId: string): void => {
            dependencies.navigate(pageId);
        },
        onRecentChatOpen: (conversationId: string): void => {
            dependencies.navigate(buildChatConversationRoute(conversationId));
        },
        onRecentChatAction: (action): void => {
            dependencies.navigate(buildChatActionRoute(action));
        }
    });
    const createBlueprints = (): Map<DashboardBlueprintId, DashboardBlueprint> => {
        return createDashboardBlueprints({
            includeProductCapabilities: productSection !== null,
            renderers: {
                renderStatusSection: () => renderStatusSection(),
                renderProductCapabilitiesSection: () => {
                    if (!productSection) {
                        throw new Error('Dashboard product capabilities renderer requires an edition contribution');
                    }
                    productSection.render();
                },
                renderPluginsSection: () => collectionsRenderers.renderPluginsSection(liveDataContext.state.plugins, (): boolean => sectionHasData('plugins')),
                renderModelsSection: () => collectionsRenderers.renderModelsSection(liveDataContext.state.models, (): boolean => sectionHasData('models')),
                renderHardwareWidgetsSection: () => hardwareSections.renderHardwareWidgetsSection(),
                renderNetworkInterfacesSection: () => hardwareSections.renderNetworkInterfacesSection(),
                renderStorageSection: () => hardwareSections.renderStorageSection(),
                renderImageCardSection: () => imageCard.renderSection(),
                renderMemoSection: () => memo.renderSection(),
                renderClockSection: () => clock.renderSection(),
                renderThroughputSection: () => throughput.renderSection(),
                renderQuickActionsSection: () => renderQuickActionsSection(),
                renderRecentChatsSection: () => recentChats.renderSection(),
                renderRequestsSection: () => renderRequestsSection(),
                renderLogs: () => logs.render(),
                getRequestDistributionSource: () => requestDistributionViewState.getSource(),
                getRequestDistributionNextSource: () => requestDistributionViewState.getNextSource(),
                buildImageCardControls: () => imageCard.buildControlsMarkup(),
                buildMemoControls: () => memo.buildControlsMarkup(),
                buildThroughputControls: () => throughput.buildControlsMarkup()
            }
        });
    };
    return {
        host,
        sectionRenderQueue,
        collectionsRenderers,
        renderStatusSection,
        statusActivity,
        renderRequestsSection,
        requestDistributionChartSizeWatcher,
        statusValueSizeWatcher,
        hardwareSections,
        imageCard,
        clock,
        throughput,
        recentChats,
        layoutEdit,
        memo,
        layout,
        logs,
        actionHandlers,
        liveDataContext,
        productSection,
        createBlueprints
    };
};

export { createDashboardRuntime };
export type { DashboardRuntime } from '@pages/dashboard/contracts/contracts.ts';
