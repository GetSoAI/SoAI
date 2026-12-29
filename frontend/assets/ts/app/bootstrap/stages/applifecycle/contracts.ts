/* SoAI - Application lifecycle authentication boundary contracts [frontend/assets/ts/app/bootstrap/stages/applifecycle/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LifecycleBackgroundOptions, LifecycleRoute } from '@app/bootstrap/stages/applifecycle/types.ts';
import type { AuthEpochIntent } from '@core/auth/public.ts';

interface LifecycleAuthHandlerHost {
    isBootstrapInProgress: () => boolean;
    handleLogin: () => Promise<void>;
    handleLogout: () => Promise<void>;
    invalidateSession: (intent: AuthEpochIntent) => void;
    refreshAccess: () => Promise<void>;
    retireSession: () => Promise<void>;
}

interface LifecycleAuthSubscriptions {
    unsubscribeLogin: () => void;
    unsubscribeLogout: () => void;
    unsubscribeEpochIntent: () => void;
    resumeDeferredLogin: (sessionNeedsHandoff: boolean) => void;
}

interface LifecycleLoginHost {
    isCurrent: () => boolean;
    setStateUninitialized: () => void;
    resetBranding: () => void;
    cleanupUiTracker: () => void;
    clearNavigationBootstrapSubscription: () => void;
    setNavigationBootstrapUnsubscribe: (value: (() => void) | null) => void;
    getCurrentRoute: () => string | null;
    resolveAuthenticatedRoute: () => string | Promise<string>;
    navigateToAuthenticatedRoute: (route: string) => Promise<void>;
    monitorConnectionStatus: () => void;
    toggleMainUI: (show: boolean, animateEntrance?: boolean) => void;
    refreshSoaiOsAccess: () => Promise<void>;
    clearConnectionSubscription: () => void;
    destroyRealtimeTransport: () => void;
    setupAuthenticatedSession: (options: { force?: boolean; initialRoute?: string | null }) => Promise<void>;
    resolveRouteComponent: (path: string) => string;
    resolveRouteKey: (route: LifecycleRoute | undefined) => string | null;
    ensureRouteRendered: (route: LifecycleRoute) => Promise<void>;
    applyBackground: (route: LifecycleRoute, options?: LifecycleBackgroundOptions) => Promise<void>;
}

interface LifecycleLogoutHost {
    clearAllTimers: () => void;
    clearNavigationBootstrapSubscription: () => void;
    clearConnectionSubscription: () => void;
    clearDataHubConnectionSubscription: () => void;
    clearRouterWarmupSubscription: () => void;
    clearSoaiOsAccess: () => void;
    resetConnectionStatus: () => void;
    resetMainStatusMonitor: () => void;
    resetStreamManager: () => void;
    resetBackgroundTasks: () => void;
    destroyRealtimeTransport: () => void;
    cleanupUiTracker: () => void;
    resetLifecycleState: () => void;
    destroyRegisteredComponents: () => Promise<void>;
    toggleMainUI: (show: boolean) => void;
    navigateToLoggedOutRoute: () => Promise<void>;
}

export type { LifecycleAuthHandlerHost, LifecycleAuthSubscriptions, LifecycleLoginHost, LifecycleLogoutHost };
