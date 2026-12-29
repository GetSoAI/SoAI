/* SoAI - Active chat stream status reconciliation loop lifecycle [frontend/assets/ts/features/chat/chatstreamservice/activeStatusReconciliationLoop.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveActiveStreamingSession } from '@features/chat/chatstreamservice/activeStreamingSession.ts';
import { startPollingLoop, type PollingLoopHandle } from '@core/concurrency/pollingLoop.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { ChatStreamSession } from '@features/chat/chatstreamservice/types.ts';
import type { ChatStreamActiveStatusSyncRunner } from '@features/chat/chatstreamservice/activeStatusSyncRunner.ts';
import type { ActiveStatusInactiveTransitionArguments } from '@features/chat/chatstreamservice/activeStatusInactiveTransition.ts';

const ACTIVE_STATUS_RECONCILE_INTERVAL_MS = 5000;

type ActiveStatusReconciliationLoop = {
    sync(): void;
    stop(reason: string): void;
};

type ActiveStatusReconciliationLoopArguments = {
    sessions: Map<string, ChatStreamSession>;
    activeStatusSyncRunner: Pick<ChatStreamActiveStatusSyncRunner, 'syncConversation'>;
    syncGeneration(): number;
    selectedConversationId(): string | null;
    followerSessions: ActiveStatusInactiveTransitionArguments['followerSessions'];
    isActive(): boolean;
    isSyncCurrent(generation: number): boolean;
    logWarning(message: string, error: Error): void;
};

const createActiveStatusReconciliationLoop = (inputArguments: ActiveStatusReconciliationLoopArguments): ActiveStatusReconciliationLoop => {
    let statusReconcileLoop: PollingLoopHandle | null = null;

    const stop = (reason: string): void => {
        statusReconcileLoop?.stop(reason);
        statusReconcileLoop = null;
    };

    const start = (): void => {
        if (statusReconcileLoop !== null && !statusReconcileLoop.signal.aborted) {
            return;
        }
        statusReconcileLoop = startPollingLoop({
            label: 'chat-stream-active-status-reconciliation',
            initialDelayMs: ACTIVE_STATUS_RECONCILE_INTERVAL_MS,
            intervalMs: ACTIVE_STATUS_RECONCILE_INTERVAL_MS,
            run: async ({ signal }): Promise<'stop' | void> => {
                const conversationId = inputArguments.selectedConversationId();
                if (conversationId === null || !resolveActiveStreamingSession(inputArguments.sessions, conversationId)) {
                    return 'stop';
                }
                const bridgeGeneration = inputArguments.syncGeneration();
                await inputArguments.activeStatusSyncRunner.syncConversation({
                    conversationId,
                    context: 'presentation',
                    generation: bridgeGeneration,
                    followerSessions: inputArguments.followerSessions,
                    isCurrent: (generation: number): boolean => !signal.aborted && generation === bridgeGeneration && inputArguments.isSyncCurrent(generation)
                });
                if (!resolveActiveStreamingSession(inputArguments.sessions, inputArguments.selectedConversationId())) {
                    return 'stop';
                }
            },
            onError: (error): 'continue' => {
                inputArguments.logWarning('Active stream status reconciliation failed', ensureError(error));
                return 'continue';
            }
        });
    };

    const sync = (): void => {
        if (!inputArguments.isActive()) {
            stop('chat-stream-websocket-bridge-inactive');
            return;
        }
        if (resolveActiveStreamingSession(inputArguments.sessions, inputArguments.selectedConversationId())) {
            start();
            return;
        }
        stop('chat-stream-websocket-bridge-idle');
    };

    return { sync, stop };
};

export { createActiveStatusReconciliationLoop };
export type { ActiveStatusReconciliationLoop };
