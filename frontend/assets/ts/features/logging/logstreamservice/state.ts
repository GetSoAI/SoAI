/* SoAI - Logging feature log stream service state [frontend/assets/ts/features/logging/logstreamservice/state.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LogLevel } from '@core/logvalidation/severity.ts';
import type { LogStreamPolicy } from '@core/realtime/eventcontracts/logStreamContracts.ts';
import type { LogEntry } from '@core/logNormalization.ts';
import { ResourceRecoverySupervisor } from '@core/realtime/streammanager/resources/resourceRecoverySupervisor.ts';
import { DEFAULT_RECONCILIATION_POLICY } from '@core/realtime/streammanager/resources/resourceReconciliationPolicy.ts';
import { DEFAULT_LOG_SOURCE, DEFAULT_REPLAY_LIMIT } from '@features/logging/logstreamservice/constants.ts';
import type { LogApi, LogStreamListener, LogSubscriber, SnapshotExpansionTask, SnapshotMeta, StreamManagerWithLogs, StreamSubscriptionHandle } from '@features/logging/logstreamservice/types.ts';

interface LogStreamMutableState {
    key: string;
    minimumLevel: LogLevel | null;
    policy: LogStreamPolicy | null;
    lastReceivedSequence: number;
    fulfilledHistoryLimit: number;
    connectionHistoryLimit: number;
    historyCurrent: boolean;
    subscribers: Map<LogStreamListener, LogSubscriber>;
    replayedSubscribers: Set<LogStreamListener>;
    logBuffer: LogEntry[];
    snapshotMeta: SnapshotMeta;
    sourceAbort: AbortController;
    connectionGeneration: number;
    connectionAbort: AbortController | null;
    recovery: ResourceRecoverySupervisor;
    recoveryStopped: boolean;
    connectionStartedAt: number;
    isConnected: boolean;
    connectionHandle: StreamSubscriptionHandle | null;
    connectPromise: Promise<StreamSubscriptionHandle | null> | null;
    streamManager: StreamManagerWithLogs | null;
    api: LogApi | null;
    currentBufferSize: number;
    pendingSnapshotExpansion: SnapshotExpansionTask | null;
    reconnectNoticeTimerId: number | null;
    maintenanceSubscription: (() => void) | null;
    recoverySuspended: boolean;
    teardownInProgress: boolean;
}

const createInitialSnapshotMeta = (source: string): SnapshotMeta => {
    return { source, limit: DEFAULT_REPLAY_LIMIT, receivedAt: Date.now() };
};

const createLogStreamMutableState = (source: string = DEFAULT_LOG_SOURCE, minimumLevel: LogLevel | null = null): LogStreamMutableState => {
    return {
        key: JSON.stringify([source, minimumLevel]),
        minimumLevel,
        policy: null,
        lastReceivedSequence: 0,
        fulfilledHistoryLimit: 0,
        connectionHistoryLimit: 0,
        historyCurrent: false,
        subscribers: new Map(),
        replayedSubscribers: new Set(),
        logBuffer: [],
        snapshotMeta: createInitialSnapshotMeta(source),
        sourceAbort: new AbortController(),
        connectionGeneration: 0,
        connectionAbort: null,
        recovery: new ResourceRecoverySupervisor(DEFAULT_RECONCILIATION_POLICY),
        recoveryStopped: false,
        connectionStartedAt: 0,
        isConnected: false,
        connectionHandle: null,
        connectPromise: null,
        streamManager: null,
        api: null,
        currentBufferSize: DEFAULT_REPLAY_LIMIT,
        pendingSnapshotExpansion: null,
        reconnectNoticeTimerId: null,
        maintenanceSubscription: null,
        recoverySuspended: false,
        teardownInProgress: false
    };
};

const resetMutableStateAfterDestroy = (state: LogStreamMutableState): void => {
    const source = state.snapshotMeta.source;
    state.sourceAbort.abort();
    state.sourceAbort = new AbortController();
    state.subscribers.clear();
    state.replayedSubscribers.clear();
    state.logBuffer = [];
    state.currentBufferSize = DEFAULT_REPLAY_LIMIT;
    state.connectionGeneration += 1;
    state.connectionAbort?.abort();
    state.connectionAbort = null;
    state.recovery.dispose();
    state.connectionStartedAt = 0;
    state.connectPromise = null;
    state.connectionHandle = null;
    state.streamManager = null;
    state.api = null;
    state.pendingSnapshotExpansion = null;
    state.reconnectNoticeTimerId = null;
    state.maintenanceSubscription = null;
    state.recoverySuspended = false;
    state.isConnected = false;
    state.teardownInProgress = false;
    state.snapshotMeta = createInitialSnapshotMeta(source);
};

export { createLogStreamMutableState, resetMutableStateAfterDestroy };
export type { LogStreamMutableState };
