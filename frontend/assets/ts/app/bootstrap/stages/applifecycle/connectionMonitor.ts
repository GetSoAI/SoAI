/* SoAI - Frontend application lifecycle connection recovery monitor [frontend/assets/ts/app/bootstrap/stages/applifecycle/connectionMonitor.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { MainStateIndicatorApi } from '@app/bootstrap/stages/applifecycle/types.ts';
import { requireAuthManager } from '@core/auth/runtime.ts';
import type { ConnectionStatus } from '@core/connectionstatus/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { drainCleanupStack, type Cleanup } from '@core/lifecycle/cleanup.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { isPageTerminating } from '@core/lifecycle/pageTermination.ts';
import { createWebSocketContractBinding, subscribeManagedWebSocketContracts } from '@core/realtime/websocketBatchSubscription.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import { getWebSocketClient } from '@core/websocketclient/service.ts';

interface ConnectionMonitorOptions {
    connectionStatus: ConnectionStatus;
    mainStateIndicator: MainStateIndicatorApi;
    recoverFreshInstallSession: () => Promise<boolean>;
    refreshPreferences: () => Promise<void>;
    verifyServerVersion: (signal?: AbortSignal) => Promise<void>;
}

const monitorLifecycleConnectionStatus = ({ connectionStatus, mainStateIndicator, recoverFreshInstallSession, refreshPreferences, verifyServerVersion }: ConnectionMonitorOptions): (() => void) => {
    const wsClient = getWebSocketClient();
    const recovery = new LifecycleScope();
    const cleanups: Cleanup[] = [];
    let recoveredConnectionEpoch: number | null = null;
    let isMonitoring = true;

    const dispose = (): void => {
        if (!isMonitoring) return;
        isMonitoring = false;
        recovery.abort('connection-monitor-disposed');
        drainCleanupStack(cleanups, (error) => errorHandler.warn('AppLifecycle', 'Connection monitor cleanup failed', error));
        mainStateIndicator.setConnectionInterrupted(false);
    };

    const markConnected = (): void => {
        if (!isMonitoring || isPageTerminating() || !wsClient.isConnected()) return;
        const auth = requireAuthManager();
        if (!auth.isAuthenticated) return;
        mainStateIndicator.setConnectionInterrupted(false);
        const connectionEpoch = wsClient.connectionEpoch;
        if (recoveredConnectionEpoch === connectionEpoch) return;
        const reconnecting = recoveredConnectionEpoch !== null;
        recoveredConnectionEpoch = connectionEpoch;
        const run = recovery.begin('connection-restored');
        const authEpoch = auth.authEpoch;
        const isCurrent = (): boolean => isMonitoring && !isPageTerminating() && recovery.isCurrent(run) && auth.authEpoch === authEpoch;
        void verifyServerVersion(run.signal).catch((error) => {
            if (isCurrent() && !isAbortError(error)) errorHandler.warn('AppLifecycle', 'Server version check during connection restore failed', ensureError(error));
        });
        void recoverFreshInstallSession()
            .then(
                async (reset) => {
                    if (reset || !reconnecting || !isCurrent() || !auth.isAuthenticated || !wsClient.isConnected()) return;
                    await refreshPreferences();
                },
                (error) => {
                    if (isCurrent() && !isAbortError(error)) errorHandler.warn('AppLifecycle', 'Fresh install recovery during connection restore failed', ensureError(error));
                }
            )
            .catch((error) => {
                if (isCurrent() && !isAbortError(error)) errorHandler.warn('AppLifecycle', 'Preference refresh during connection restore failed', ensureError(error));
            });
    };

    try {
        cleanups.push(
            subscribeManagedWebSocketContracts({
                label: 'LifecycleConnectionRuntime',
                subscribe: (eventType, handler) => wsClient.subscribe(eventType, handler),
                events: [
                    createWebSocketContractBinding({
                        contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.connected,
                        handler: (_payload, context) => {
                            if (context.connectionEpoch === wsClient.connectionEpoch) markConnected();
                        }
                    }),
                    createWebSocketContractBinding({
                        contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.disconnected,
                        handler: (payload, context) => {
                            if (!isMonitoring || isPageTerminating() || context.connectionEpoch !== wsClient.connectionEpoch) return;
                            const run = recovery.begin('connection-interrupted');
                            if (payload.sessionClosure === 'rotate') {
                                const auth = requireAuthManager();
                                const authEpoch = auth.authEpoch;
                                void auth
                                    .recoverRotatedSession()
                                    .then(() => {
                                        if (isMonitoring && recovery.isCurrent(run) && auth.isAuthenticated) wsClient.resumeAfterSessionRotation();
                                    })
                                    .catch((error) => {
                                        if (!isMonitoring || !recovery.isCurrent(run) || auth.authEpoch !== authEpoch || isAbortError(error)) return;
                                        mainStateIndicator.setConnectionInterrupted(true);
                                        errorHandler.warn('AppLifecycle', 'Rotated session recovery failed', ensureError(error));
                                    });
                                return;
                            }
                            if (payload.sessionClosure === 'invalidate') {
                                mainStateIndicator.setConnectionInterrupted(false);
                                const auth = requireAuthManager();
                                let authEpoch = auth.authEpoch;
                                void Promise.resolve()
                                    .then(() => {
                                        if (!isMonitoring || !recovery.isCurrent(run) || auth.authEpoch !== authEpoch) return;
                                        const invalidation = auth.invalidateSession();
                                        authEpoch = auth.authEpoch;
                                        return invalidation;
                                    })
                                    .catch((error) => {
                                        if (!isMonitoring || !recovery.isCurrent(run) || auth.authEpoch !== authEpoch || isAbortError(error)) return;
                                        errorHandler.warn('AppLifecycle', 'Revoked session cleanup failed', ensureError(error));
                                    });
                                return;
                            }
                            if (payload.reason !== 'maintenance') mainStateIndicator.setConnectionInterrupted(true);
                        }
                    })
                ]
            })
        );
        cleanups.push(
            connectionStatus.subscribe((event) => {
                if (event.connected) markConnected();
            })
        );
        if (wsClient.isConnected()) markConnected();
    } catch (error) {
        dispose();
        throw ensureError(error);
    }

    return dispose;
};

export { monitorLifecycleConnectionStatus };
