/* SoAI - Shared layout sidebar effects [frontend/assets/ts/core/layout/sidebar/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setBackDismissal } from '@core/backDismissal.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { Router } from '@core/routing/router/Router.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import type { SidebarBusyIndicatorRegistry } from '@core/layout/sidebar/busyIndicatorRegistry.ts';
import type { AuthManagerContract, ComponentRegistryContract, SidebarNavigationIntent, UserInfo } from '@core/layout/sidebar/contracts.ts';
import { cacheSidebarDomRefs, clearSidebarMenu, getSidebarDomRef, getSidebarMenuElement } from '@core/layout/sidebar/domRefs.ts';
import type { SidebarDisposerCandidate } from '@core/layout/sidebar/disposers.ts';
import type { SidebarLifecycleDependencies, SidebarRefreshDependencies } from '@core/layout/sidebar/lifecycle.ts';
import { navigateSidebarTo, syncSidebarWithCurrentRoute } from '@core/layout/sidebar/navigation.ts';
import type { SidebarLinkIndicatorController } from '@core/layout/sidebar/linkIndicator.ts';
import { subscribeChatCompletionWatcher } from '@core/layout/sidebar/chatCompletionWatcher.ts';
import { subscribeChatStreamingWatcher } from '@core/layout/sidebar/chatStreamingWatcher.ts';
import { subscribeAutomationRunWatcher } from '@core/layout/sidebar/automationRunWatcher.ts';
import type { SidebarPluginIndicatorController } from '@core/layout/sidebar/pluginIndicator.ts';
import { getVisibleSidebarConfig, loadSidebarGrantedActions, syncSidebarExpandedWidth, updateSidebarMainStateIndicator } from '@core/layout/sidebar/service.ts';
import { setupSidebarAuthListener, setupSidebarCustomizationListener, setupSidebarFirstRunListener, setupSidebarLanguageListener, type SidebarSessionListenerDependencies } from '@core/layout/sidebar/sessionListeners.ts';
import type { SidebarState } from '@core/layout/sidebar/state.ts';
import { canSidebarHoverPeek, compactSidebarState, handleSidebarResize, isSidebarExpanded, setSidebarHoverPeekState, toggleSidebarState, updateSidebarStateUI } from '@core/layout/sidebar/stateUi.ts';
import { subscribeSidebarTaskBusyWatcher } from '@core/layout/sidebar/taskBusyWatcher.ts';
import type { SidebarVersionController } from '@core/layout/sidebar/version.ts';
import type { SidebarConfigEntry } from '@core/layout/sidebar/view.ts';

interface SidebarDependencyBundle {
    refreshDependencies: SidebarRefreshDependencies;
    lifecycleDependencies: SidebarLifecycleDependencies;
}

interface SidebarStateOwner {
    domRefs: Map<string, HTMLElement | null>;
    state: SidebarState;
    routeComponentMap: Record<string, string>;
    adminOnlyItems: Set<string>;
    getCurrentUser: () => UserInfo | null;
    setCurrentUser: (user: UserInfo | null) => void;
    updateInitialized: (value: boolean) => void;
    getInstanceId: () => string | null;
}

interface SidebarIndicatorOwners {
    pluginIndicator: SidebarPluginIndicatorController;
    chatIndicator: SidebarLinkIndicatorController;
    busyIndicatorRegistry: SidebarBusyIndicatorRegistry;
    automationRunningIndicator: SidebarLinkIndicatorController;
    versionController: SidebarVersionController;
}

interface SidebarRenderingOwner {
    readonly config: readonly SidebarConfigEntry[];
    renderSidebarEntries: (entries: SidebarConfigEntry[]) => Promise<void>;
}

interface SidebarServiceAccess {
    getAuthManager: () => AuthManagerContract | null;
    getRouter: () => Router | null;
    getComponentRegistry: () => ComponentRegistryContract | null;
    addSessionDisposer: (functionValue: SidebarDisposerCandidate) => () => void;
    flushSessionDisposers: () => void;
    on: (target: EventTarget | Element, eventName: string, handler: (event: Event) => void) => () => void;
    setTimer: (handler: () => void, delay: number) => number | null;
    clearTimer: (timerId: number) => void;
    refreshSidebar: (options?: { syncRoute?: boolean }) => Promise<void>;
    filterModelDependentNavigation: (entries: SidebarConfigEntry[]) => SidebarConfigEntry[];
}

interface SidebarLifecycleOwner {
    initializeModelDependentNavigation: () => Promise<void>;
    cleanupModelDependentNavigation: () => void;
    cleanupResources: () => Promise<void>;
}

interface SidebarDependencyContext {
    stateOwner: SidebarStateOwner;
    indicators: SidebarIndicatorOwners;
    rendering: SidebarRenderingOwner;
    services: SidebarServiceAccess;
    lifecycle: SidebarLifecycleOwner;
}

const createSidebarDependencyBundle = (context: SidebarDependencyContext): SidebarDependencyBundle => {
    const grantedActionsRequests = new LatestRequestController();

    const refreshGrantedActionsForUser = async (user: UserInfo | null): Promise<void> => {
        await grantedActionsRequests.runLatest(async (request) => {
            context.stateOwner.state.grantedActions = new Set();
            context.stateOwner.state.permissionsUnavailable = false;
            try {
                const grantedActions = await loadSidebarGrantedActions(user, request.signal);
                if (request.isCurrent()) context.stateOwner.state.grantedActions = grantedActions;
            } catch (error) {
                const runtimeError = ensureError(error);
                if (request.isStale() || isAbortError(runtimeError)) return;
                context.stateOwner.state.permissionsUnavailable = true;
                errorHandler.warn('Sidebar', 'Permissions unavailable', runtimeError);
            }
        });
    };

    const updateExpandedWidth = (): void => {
        syncSidebarExpandedWidth(getSidebarDomRef(context.stateOwner.domRefs, 'sidebar'));
    };

    const { state, domRefs } = context.stateOwner;
    const updateMainState = (): void => updateSidebarMainStateIndicator(context.services.getComponentRegistry(), state);
    const compactSidebar = (): void => {
        if (compactSidebarState(state)) updateInteractionState();
    };
    const projectState = (): void => {
        updateSidebarStateUI(state, domRefs, context.indicators.versionController, updateMainState);
        const sidebar = domRefs.get('sidebar');
        if (sidebar) setBackDismissal(sidebar, state.mobile && state.mobileOpen ? compactSidebar : null);
    };
    const syncCurrentRoute = (): void => syncSidebarWithCurrentRoute(context.services.getRouter(), getSidebarMenuElement(domRefs), context.stateOwner.routeComponentMap);

    const updateInteractionState = (): void => {
        projectState();
        if (isSidebarExpanded(state)) updateExpandedWidth();
    };

    const projectStateAndWidth = (): void => {
        projectState();
        updateExpandedWidth();
    };

    const handleResize = (): void => {
        handleSidebarResize(state);
        projectStateAndWidth();
    };

    const sessionListenerDependencies: SidebarSessionListenerDependencies = {
        on: (target: EventTarget | Element, event: string, handler: EventListener) => context.services.on(target, event, handler),
        addSessionDisposer: (functionValue: SidebarDisposerCandidate) => context.services.addSessionDisposer(functionValue),
        refreshSidebar: (options?: { syncRoute?: boolean }) => context.services.refreshSidebar(options),
        refreshPluginIndicatorFromStorage: () => context.indicators.pluginIndicator.refreshFromStorage(),
        setCurrentUser: (user: UserInfo | null) => {
            context.stateOwner.setCurrentUser(user);
        },
        refreshGrantedActions: (user: UserInfo | null) => refreshGrantedActionsForUser(user),
        getAuthManager: () => context.services.getAuthManager()
    };

    const refreshDependencies: SidebarRefreshDependencies = {
        getVisibleConfig: () => {
            const entries = context.services.filterModelDependentNavigation(getVisibleSidebarConfig(context.rendering.config, context.stateOwner.adminOnlyItems, context.stateOwner.getCurrentUser(), state.grantedActions));
            if (context.stateOwner.state.permissionsUnavailable) entries.push({ type: 'unavailable', id: 'permissions-unavailable' });
            return entries;
        },
        renderSidebarEntries: (entries: SidebarConfigEntry[]) => context.rendering.renderSidebarEntries(entries),
        syncExpandedWidth: updateExpandedWidth,
        syncWithCurrentRoute: syncCurrentRoute,
        refreshIndicators: () => {
            updateMainState();
            context.indicators.pluginIndicator.updateIndicator();
            context.indicators.chatIndicator.updateIndicator();
            context.indicators.busyIndicatorRegistry.updateIndicators();
            context.indicators.automationRunningIndicator.updateIndicator();
        }
    };

    const lifecycleDependencies: SidebarLifecycleDependencies = {
        dom: {
            cacheDom: () => cacheSidebarDomRefs(context.stateOwner.domRefs),
            getDomRef: (key: string) => getSidebarDomRef(context.stateOwner.domRefs, key),
            getMenuElement: () => getSidebarMenuElement(context.stateOwner.domRefs),
            cleanupMenu: () => clearSidebarMenu(context.stateOwner.domRefs)
        },
        session: {
            flushSessionDisposers: () => {
                const sidebar = domRefs.get('sidebar');
                if (sidebar) setBackDismissal(sidebar, null);
                grantedActionsRequests.invalidate();
                context.services.flushSessionDisposers();
            },
            captureAuthSnapshot: async () => {
                const currentUser = context.services.getAuthManager()?.user ?? null;
                context.stateOwner.setCurrentUser(currentUser);
                await refreshGrantedActionsForUser(currentUser);
            },
            on: (target: EventTarget | Element, eventName: string, handler: (event: Event) => void) => context.services.on(target, eventName, handler),
            setTimer: (handler: () => void, delay: number) => context.services.setTimer(handler, delay),
            clearTimer: (timerId: number) => context.services.clearTimer(timerId),
            addSessionDisposer: (functionValue: SidebarDisposerCandidate) => context.services.addSessionDisposer(functionValue)
        },
        presentation: {
            setupResponsive: () => {
                context.services.addSessionDisposer(context.services.on(window, 'resize', handleResize));
                context.services.addSessionDisposer(context.services.on(window, INTERFACE_SCALE_CHANGED_EVENT, handleResize));
                context.services.addSessionDisposer(context.services.on(document.fonts, 'loadingdone', handleResize));
            },
            refreshPluginIndicatorFromStorage: () => context.indicators.pluginIndicator.refreshFromStorage(),
            updateStateUI: projectStateAndWidth,
            compactSidebar,
            toggleSidebar: () => {
                const sidebar = getSidebarDomRef(domRefs, 'sidebar');
                const hoverPeekOpening = state.peeking && sidebar !== null && sidebar.getAnimations().some((animation) => animation instanceof CSSTransition && animation.transitionProperty === 'width' && animation.playState === 'running');
                toggleSidebarState(state, hoverPeekOpening);
                updateInteractionState();
            },
            isExpanded: () => isSidebarExpanded(context.stateOwner.state),
            canHoverPeek: () => canSidebarHoverPeek(context.stateOwner.state),
            isHoverPeeking: () => context.stateOwner.state.peeking,
            setHoverPeek: (peeking: boolean) => {
                if (setSidebarHoverPeekState(state, peeking)) updateInteractionState();
            },
            navigateTo: (pageId: string, intent?: SidebarNavigationIntent) => navigateSidebarTo(context.services.getRouter(), pageId, getSidebarMenuElement(context.stateOwner.domRefs), intent),
            refreshSidebar: (options?: { syncRoute?: boolean }) => context.services.refreshSidebar(options),
            handleResize,
            syncWithCurrentRoute: syncCurrentRoute
        },
        subscriptions: {
            setupChatCompletionWatcher: () => context.services.addSessionDisposer(subscribeChatCompletionWatcher(context.indicators.chatIndicator)),
            setupChatStreamingWatcher: () => context.services.addSessionDisposer(subscribeChatStreamingWatcher(context.indicators.busyIndicatorRegistry)),
            setupTaskBusyWatcher: () => context.services.addSessionDisposer(subscribeSidebarTaskBusyWatcher(context.indicators.busyIndicatorRegistry)),
            setupAutomationRunWatcher: () => context.services.addSessionDisposer(subscribeAutomationRunWatcher(context.indicators.automationRunningIndicator)),
            setupLanguageListener: () => setupSidebarLanguageListener(sessionListenerDependencies),
            setupSidebarCustomizationListener: () => setupSidebarCustomizationListener(sessionListenerDependencies),
            setupFirstRunListener: () => setupSidebarFirstRunListener(sessionListenerDependencies),
            setupAuthListener: () => setupSidebarAuthListener(sessionListenerDependencies),
            initializeVersionSources: () => terminateHandledPromise(context.indicators.versionController.initializeSources()),
            clearBusyIndicators: () => context.indicators.busyIndicatorRegistry.clear(),
            destroyVersionController: () => context.indicators.versionController.destroy()
        },
        runtime: {
            initializeModelDependentNavigation: () => context.lifecycle.initializeModelDependentNavigation(),
            cleanupModelDependentNavigation: () => context.lifecycle.cleanupModelDependentNavigation(),
            updateInitialized: (value: boolean) => context.stateOwner.updateInitialized(value),
            getInstanceId: () => context.stateOwner.getInstanceId(),
            cleanupResources: () => context.lifecycle.cleanupResources()
        }
    };

    return { refreshDependencies, lifecycleDependencies };
};

export { createSidebarDependencyBundle };
export type { SidebarDependencyContext };
