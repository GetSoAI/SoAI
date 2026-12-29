/* SoAI - Frontend application session [frontend/assets/ts/app/bootstrap/stages/applifecycle/session.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { cleanupLifecycleTracker, clearLifecycleSubscriptionState, runLifecycleStep } from '@app/bootstrap/stages/applifecycle/actions.ts';
import type { LifecycleLoginHost, LifecycleLogoutHost } from '@app/bootstrap/stages/applifecycle/contracts.ts';
import { ensureBootstrapRouteRendered, ensureRouteRendered, resolveLoggedOutRoute, resolveNavigationRoute, resolveRouteKey } from '@app/bootstrap/stages/applifecycle/routing.ts';
import { resetAuthenticatedSessionServices } from '@app/bootstrap/stages/sessionServices.ts';
import type { AppLifecycleDependencies, LifecycleBackgroundOptions, LifecycleRoute } from '@app/bootstrap/stages/applifecycle/types.ts';
import { isString } from '@core/typeGuards.ts';
import { getBranding } from '@core/branding/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { runCleanup } from '@core/lifecycle/cleanup.ts';
import { onFocusedNavigation } from '@core/navigationEvents.ts';
import type { ResourceTracker } from '@core/resourcetracker/service.ts';
import { AUTH_ROUTE_LOGIN, AUTH_ROUTE_WIZARD, isAuthRouteComponent } from '@core/routing/router/authRouteTarget.ts';
import { destroyWebSocketClient } from '@core/websocketclient/service.ts';

interface AppLifecycleLoginOptions {
    dependencies: AppLifecycleDependencies;
    uiTracker: ResourceTracker | null;
    setUiTracker: (value: ResourceTracker | null) => void;
    navigationBootstrapUnsubscribe: (() => void) | null;
    setNavigationBootstrapUnsubscribe: (value: (() => void) | null) => void;
    setStateUninitialized: () => void;
    monitorConnectionStatus: () => void;
    toggleMainUI: (show: boolean, animateEntrance?: boolean) => void;
    resolveAuthenticatedRoute: () => string | Promise<string>;
    navigateToAuthenticatedRoute: (route: string) => Promise<void>;
    refreshSoaiOsAccess: () => Promise<void>;
    connectionSubscription: (() => void) | null;
    setConnectionSubscription: (value: (() => void) | null) => void;
    setupAuthenticatedSession: (options: { force?: boolean; initialRoute?: string | null }) => Promise<void>;
    applyBackground: (route: LifecycleRoute, options?: LifecycleBackgroundOptions) => Promise<void>;
}

interface AppLifecycleLogoutOptions {
    routeDisposition: 'navigate' | 'defer';
    dependencies: AppLifecycleDependencies;
    uiTracker: ResourceTracker | null;
    setUiTracker: (value: ResourceTracker | null) => void;
    navigationBootstrapUnsubscribe: (() => void) | null;
    setNavigationBootstrapUnsubscribe: (value: (() => void) | null) => void;
    connectionSubscription: (() => void) | null;
    setConnectionSubscription: (value: (() => void) | null) => void;
    dataHubConnectionSubscription: (() => void) | null;
    setDataHubConnectionSubscription: (value: (() => void) | null) => void;
    routerWarmupUnsubscribe: (() => void) | null;
    setRouterWarmupUnsubscribe: (value: (() => void) | null) => void;
    resetLifecycleState: () => void;
    destroyRegisteredComponents: () => Promise<void>;
    toggleMainUI: (show: boolean) => void;
}

export const handleLifecycleLogin = async ({ isCurrent, setStateUninitialized, resetBranding, cleanupUiTracker, clearNavigationBootstrapSubscription, setNavigationBootstrapUnsubscribe, getCurrentRoute, resolveAuthenticatedRoute, navigateToAuthenticatedRoute, monitorConnectionStatus, toggleMainUI, refreshSoaiOsAccess, clearConnectionSubscription, destroyRealtimeTransport, setupAuthenticatedSession, resolveRouteKey, resolveRouteComponent, ensureRouteRendered, applyBackground }: LifecycleLoginHost): Promise<void> => {
    if (!isCurrent()) return;
    const animateShellEntrance = isAuthRouteComponent(resolveRouteComponent(getCurrentRoute() ?? ''));
    let handoffTask: Promise<void> | null = null;
    let unsubscribe: (() => void) | null = null;
    let shellHandoffPending = false;
    let sessionReady = false;
    let shellPresented = false;

    const disposeNavigationSubscription = (): void => {
        const dispose = unsubscribe;
        unsubscribe = null;
        shellHandoffPending = false;
        runCleanup(dispose, (runtimeError) => {
            errorHandler.warn('AppLifecycle', 'Login navigation subscription cleanup failed', runtimeError);
        });
    };

    const sessionSetupTask = (async (): Promise<void> => {
        cleanupUiTracker();
        clearNavigationBootstrapSubscription();
        if (!isCurrent()) return;
        await refreshSoaiOsAccess();
        if (!isCurrent()) return;
        await runLifecycleStep('login', 'Connection subscription cleanup', clearConnectionSubscription);
        if (!isCurrent()) return;
        await runLifecycleStep('login', 'Realtime transport reset', destroyRealtimeTransport);
        if (!isCurrent()) return;
        await setupAuthenticatedSession({ force: true, initialRoute: null });
        if (!isCurrent()) return;
        monitorConnectionStatus();
        sessionReady = true;
    })();

    const completeUiHandoff = (route: LifecycleRoute): Promise<void> => {
        if (handoffTask) return handoffTask;
        handoffTask = (async () => {
            await sessionSetupTask;
            if (!isCurrent()) return;
            const current = getCurrentRoute() ?? resolveRouteKey(route);
            let key = current && resolveRouteComponent(current) !== AUTH_ROUTE_LOGIN ? current : resolveAuthenticatedRoute();
            if (!isString(key)) {
                const destination = await key;
                if (!isCurrent()) return;
                const latest = getCurrentRoute();
                key = latest && latest !== current && resolveRouteComponent(latest) !== AUTH_ROUTE_LOGIN ? latest : destination;
            }
            await navigateToAuthenticatedRoute(key);
            if (!isCurrent()) return;
            setStateUninitialized();
            resetBranding();
            if (!isCurrent()) return;
            await ensureRouteRendered(key);
            if (!isCurrent()) return;
            key = getCurrentRoute() ?? key;
            const showShell = !isAuthRouteComponent(resolveRouteComponent(key));
            if (!showShell || !shellPresented) toggleMainUI(showShell, animateShellEntrance && showShell);
            shellPresented = showShell;
            if (showShell) disposeNavigationSubscription();
            else {
                shellHandoffPending = true;
                setNavigationBootstrapUnsubscribe(disposeNavigationSubscription);
            }
            if (!isCurrent()) return;
            await applyBackground(key, { forceDetection: true });
        })();
        return handoffTask;
    };

    unsubscribe = onFocusedNavigation((detail) => {
        if (unsubscribe && !shellHandoffPending && !shellPresented && sessionReady && isCurrent()) {
            const route = resolveRouteKey(resolveNavigationRoute(detail));
            if (route && !isAuthRouteComponent(resolveRouteComponent(route))) {
                toggleMainUI(true, animateShellEntrance);
                shellPresented = true;
            }
        }
        if (shellHandoffPending) {
            if (!isCurrent()) {
                disposeNavigationSubscription();
                return;
            }
            const route = getCurrentRoute() ?? resolveRouteKey(resolveNavigationRoute(detail));
            if (!route || isAuthRouteComponent(resolveRouteComponent(route))) return;
            disposeNavigationSubscription();
            toggleMainUI(true, animateShellEntrance);
            terminateHandledPromise(runLifecycleStep('login', 'Wizard shell background', () => applyBackground(route, { forceDetection: true })));
            return;
        }
        terminateHandledPromise(completeUiHandoff(resolveNavigationRoute(detail)));
    });

    let completed = false;
    try {
        await sessionSetupTask;
        await completeUiHandoff(getCurrentRoute());
        completed = true;
    } finally {
        if (!completed || !shellHandoffPending) disposeNavigationSubscription();
    }
};

export const handleLifecycleLogout = async ({ clearAllTimers, clearNavigationBootstrapSubscription, clearConnectionSubscription, clearDataHubConnectionSubscription, clearRouterWarmupSubscription, clearSoaiOsAccess, resetConnectionStatus, resetMainStatusMonitor, resetStreamManager, resetBackgroundTasks, destroyRealtimeTransport, cleanupUiTracker, resetLifecycleState, destroyRegisteredComponents, toggleMainUI, navigateToLoggedOutRoute }: LifecycleLogoutHost): Promise<void> => {
    await runLifecycleStep('logout', 'Lifecycle pre-cleanup', () => {
        clearAllTimers();
        clearNavigationBootstrapSubscription();
        clearConnectionSubscription();
        clearDataHubConnectionSubscription();
        clearRouterWarmupSubscription();
        clearSoaiOsAccess();
        resetConnectionStatus();
        resetMainStatusMonitor();
        resetStreamManager();
        resetBackgroundTasks();
        destroyRealtimeTransport();
    });
    await runLifecycleStep('logout', 'Authenticated session service reset', () => resetAuthenticatedSessionServices());
    await runLifecycleStep('logout', 'UI tracker cleanup', () => {
        cleanupUiTracker();
    });
    await runLifecycleStep('logout', 'Lifecycle state reset', () => {
        resetLifecycleState();
    });
    await runLifecycleStep('logout', 'Registered component teardown', () => destroyRegisteredComponents());
    toggleMainUI(false);
    await navigateToLoggedOutRoute();
};

export const runAppLifecycleLogin = async (options: AppLifecycleLoginOptions): Promise<void> => {
    const epoch = options.dependencies.auth.authEpoch;
    await handleLifecycleLogin({
        isCurrent: () => options.dependencies.auth.authEpoch === epoch && options.dependencies.auth.isAuthenticated,
        setStateUninitialized: options.setStateUninitialized,
        resetBranding: () => {
            getBranding().updateAllLogos();
        },
        cleanupUiTracker: () => {
            options.setUiTracker(cleanupLifecycleTracker(options.uiTracker));
        },
        clearNavigationBootstrapSubscription: () => {
            clearLifecycleSubscriptionState(options.navigationBootstrapUnsubscribe, options.setNavigationBootstrapUnsubscribe);
        },
        setNavigationBootstrapUnsubscribe: options.setNavigationBootstrapUnsubscribe,
        getCurrentRoute: () => options.dependencies.router.getCurrentRoute() ?? options.dependencies.router.getRouteFromHash(),
        resolveAuthenticatedRoute: options.resolveAuthenticatedRoute,
        navigateToAuthenticatedRoute: options.navigateToAuthenticatedRoute,
        monitorConnectionStatus: options.monitorConnectionStatus,
        toggleMainUI: options.toggleMainUI,
        refreshSoaiOsAccess: options.refreshSoaiOsAccess,
        clearConnectionSubscription: () => {
            clearLifecycleSubscriptionState(options.connectionSubscription, options.setConnectionSubscription);
        },
        destroyRealtimeTransport: () => {
            options.dependencies.streamManager.resetAllResourceRuntimeState();
            destroyWebSocketClient();
        },
        setupAuthenticatedSession: options.setupAuthenticatedSession,
        resolveRouteKey,
        resolveRouteComponent: (path) => options.dependencies.router.parseRoute(path)?.route.component ?? path,
        ensureRouteRendered: async () => {
            await ensureBootstrapRouteRendered(options.dependencies.router, epoch);
        },
        applyBackground: options.applyBackground
    });
};

export const runAppLifecycleLogout = async (options: AppLifecycleLogoutOptions): Promise<void> => {
    const { auth, router } = options.dependencies;
    const epoch = auth.authEpoch;
    await handleLifecycleLogout({
        clearAllTimers: () => {
            options.uiTracker?.clearAllTimers();
        },
        clearNavigationBootstrapSubscription: () => {
            clearLifecycleSubscriptionState(options.navigationBootstrapUnsubscribe, options.setNavigationBootstrapUnsubscribe);
        },
        clearConnectionSubscription: () => {
            clearLifecycleSubscriptionState(options.connectionSubscription, options.setConnectionSubscription);
        },
        clearDataHubConnectionSubscription: () => {
            clearLifecycleSubscriptionState(options.dataHubConnectionSubscription, options.setDataHubConnectionSubscription);
        },
        clearRouterWarmupSubscription: () => {
            clearLifecycleSubscriptionState(options.routerWarmupUnsubscribe, options.setRouterWarmupUnsubscribe);
        },
        clearSoaiOsAccess: () => options.dependencies.soaiOsCapabilities.clearAccess(),
        resetConnectionStatus: () => options.dependencies.connectionStatus.reset(),
        resetMainStatusMonitor: () => options.dependencies.mainStatusMonitor.reset(),
        resetStreamManager: () => options.dependencies.streamManager.reset(),
        resetBackgroundTasks: () => {
            if (options.dependencies.backgroundTasks.reset) {
                options.dependencies.backgroundTasks.reset();
            }
        },
        destroyRealtimeTransport: () => destroyWebSocketClient(),
        cleanupUiTracker: () => {
            options.setUiTracker(cleanupLifecycleTracker(options.uiTracker));
        },
        resetLifecycleState: options.resetLifecycleState,
        destroyRegisteredComponents: options.destroyRegisteredComponents,
        toggleMainUI: options.toggleMainUI,
        navigateToLoggedOutRoute: async () => {
            if (options.routeDisposition !== 'navigate' || auth.authEpoch !== epoch || auth.isAuthenticated) return;
            const route = resolveLoggedOutRoute(auth.getWizardStatusSnapshot());
            if (route !== AUTH_ROUTE_WIZARD) {
                await router.navigate(route, { force: true });
                return;
            }
            await router.navigate(route, { force: true, replace: true });
            if (auth.authEpoch === epoch && !auth.isAuthenticated) await ensureRouteRendered({ route, router });
        }
    });
};
