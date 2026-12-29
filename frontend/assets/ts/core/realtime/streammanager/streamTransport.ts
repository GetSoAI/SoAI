/* SoAI - Frontend realtime WebSocket transport ownership [frontend/assets/ts/core/realtime/streammanager/streamTransport.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { resolveLogSource } from '@core/realtime/streammanager/logSnapshotNormalization.ts';
import { LiveResourceInterestState } from '@core/realtime/streammanager/resources/liveResourceInterests.ts';
import type { LogLevel } from '@core/logvalidation/severity.ts';
import { streamLogs, type StreamLogHandlers, type StreamLogsOptions } from '@core/realtime/streammanager/transport/logStream.ts';
import { initializeStreamWebSocket } from '@core/realtime/streammanager/transport/webSocketLifecycle.ts';
import type { AuthManagerContract, StreamSafeCallback, StreamSafeCallbackArgument, StreamWebSocketClient } from '@core/realtime/streammanager/types.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { isObject } from '@core/typeGuards.ts';
import { LifecycleCancellationError, isLifecycleCancellationError } from '@core/errors/lifecycleCancellation.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { withTimeout } from '@core/primitives/withTimeout.ts';
import { CONNECTION_WAIT_TIMEOUT_MS } from '@core/websocketclient/constants.ts';
import type { WebSocketDispatchContext } from '@core/websocketclient/types.ts';
import { WEBSOCKET_EVENT_TYPES, WEBSOCKET_LIFECYCLE_EVENT_TYPES } from '@core/websocketEvents.ts';

const MODULE = 'StreamManager';

interface StreamTransportRuntime {
    auth: AuthManagerContract | null;
    onInterestRejected(resources: readonly string[], reason: 'forbidden' | 'rejected'): void;
}

type StreamEventListener = (eventType: string, data: JsonValue, context: WebSocketDispatchContext) => void | Promise<void>;
type StreamConnectedListener = () => void | Promise<void>;

interface LogStreamOptions {
    minimumLevel?: LogLevel | null;
    historyLimit?: number;
}

class StreamTransport {
    #auth: AuthManagerContract | null;
    readonly #onInterestRejected: StreamTransportRuntime['onInterestRejected'];
    #interests = new LiveResourceInterestState();
    #connectedEpoch: number | null = null;
    #eventListeners = new Set<StreamEventListener>();
    #connectedListeners = new Set<StreamConnectedListener>();
    #webSocket: StreamWebSocketClient | null = null;
    #eventUnsubscribe: (() => void) | null = null;
    #connectedUnsubscribe: (() => void) | null = null;
    #disposed = false;

    constructor(runtime: StreamTransportRuntime) {
        this.#auth = runtime.auth;
        this.#onInterestRejected = runtime.onInterestRejected;
    }

    get webSocket(): StreamWebSocketClient | null {
        return this.#webSocket;
    }

    initialize(): void {
        if (this.#disposed) throw new LifecycleCancellationError('Stream transport is disposed', 'stream-transport-disposed');
        this.#connectedEpoch = null;
        this.#interests.disconnect('chat-presentation-interest-transport-reinitialized');
        const result = initializeStreamWebSocket({
            module: MODULE,
            isAuthenticated: this.#auth?.isAuthenticated === true,
            currentWsSub: this.#eventUnsubscribe,
            currentConnectedSub: this.#connectedUnsubscribe,
            hasAssignedWebSocket: (candidate) => this.#webSocket === candidate,
            safeCall: (callback, ...inputArguments) => this.#safe(callback, ...inputArguments),
            handleAllEvents: (eventType, data, context, signal) => this.#handleIncomingEvent(eventType, data, context, signal),
            onConnected: (signal) => this.#emitConnected(signal)
        });
        this.#webSocket = result.ws;
        this.#eventUnsubscribe = result.wsSub;
        this.#connectedUnsubscribe = result.wsConnectedSub;
        this.#webSocket?.connect();
        if (this.#webSocket?.isConnected()) this.#safe(result.synchronizeConnected);
    }

    ensureInitialized(): StreamWebSocketClient | null {
        if (this.#disposed) throw new LifecycleCancellationError('Stream transport is disposed', 'stream-transport-disposed');
        if (!this.#webSocket || this.#webSocket.isDestroyed?.() === true) this.initialize();
        return this.#webSocket;
    }

    subscribeEvents(listener: StreamEventListener): () => void {
        this.#requireActive();
        this.#eventListeners.add(listener);
        return () => this.#eventListeners.delete(listener);
    }

    subscribeConnected(listener: StreamConnectedListener): () => void {
        this.#requireActive();
        this.#connectedListeners.add(listener);
        return () => this.#connectedListeners.delete(listener);
    }

    async #emitEvent(eventType: string, data: JsonValue, context: WebSocketDispatchContext, signal: AbortSignal): Promise<void> {
        for (const listener of [...this.#eventListeners]) {
            if (signal.aborted || this.#disposed || context.connectionEpoch !== this.#webSocket?.connectionEpoch) return;
            try {
                await listener(eventType, data, context);
            } catch (error) {
                const runtimeError = ensureError(error);
                if (!isAbortError(runtimeError) && !isLifecycleCancellationError(runtimeError)) errorHandler.error(MODULE, 'Transport handler failed', runtimeError);
            }
        }
    }

    async #handleIncomingEvent(eventType: string, data: JsonValue, context: WebSocketDispatchContext, signal: AbortSignal): Promise<void> {
        if (signal.aborted || this.#disposed || context.connectionEpoch !== this.#webSocket?.connectionEpoch) return;
        if (eventType === WEBSOCKET_LIFECYCLE_EVENT_TYPES.CONNECTED) {
            this.#adoptConnectedEpoch(context.connectionEpoch);
        }
        if (eventType === WEBSOCKET_LIFECYCLE_EVENT_TYPES.DISCONNECTED) {
            this.#connectedEpoch = null;
            this.#interests.disconnect('chat-presentation-interest-connection-closed');
        }
        if (eventType === WEBSOCKET_EVENT_TYPES.RESOURCE_INTERESTS_APPLIED || eventType === WEBSOCKET_EVENT_TYPES.INVALID_RESOURCE_INTEREST) {
            if (this.#connectedEpoch !== context.connectionEpoch) return;
            const outcome = this.#interests.parseServerEvent(eventType, data);
            if (outcome.type === 'acknowledged') {
                this.#interests.acknowledge(outcome.generation);
            } else if (outcome.type === 'forbidden') {
                this.#interests.excludeForbidden(outcome.generation, outcome.resources);
                this.#onInterestRejected(outcome.resources, outcome.type);
                this.#syncOwned('Authorized live resource interest sync');
            } else if (outcome.type === 'rejected') {
                this.#interests.reject(outcome.generation);
                this.#onInterestRejected(outcome.resources, outcome.type);
            }
            return;
        }
        await this.#emitEvent(eventType, data, context, signal);
    }

    #adoptConnectedEpoch(connectionEpoch: number): void {
        if (this.#connectedEpoch === connectionEpoch) return;
        this.#connectedEpoch = connectionEpoch;
        this.#interests.disconnect('chat-presentation-interest-connection-replaced');
    }

    async #emitConnected(signal: AbortSignal): Promise<void> {
        const webSocket = this.#webSocket;
        if (signal.aborted || !webSocket?.isConnected()) return;
        const connectionEpoch = webSocket.connectionEpoch;
        this.#adoptConnectedEpoch(connectionEpoch);
        for (const listener of [...this.#connectedListeners]) {
            if (signal.aborted || this.#disposed || this.#webSocket !== webSocket || this.#connectedEpoch !== connectionEpoch) return;
            try {
                await listener();
            } catch (error) {
                const runtimeError = ensureError(error);
                if (!isAbortError(runtimeError) && !isLifecycleCancellationError(runtimeError)) errorHandler.error(MODULE, 'Transport connected handler failed', runtimeError);
            }
        }
    }

    #safe(callback: StreamSafeCallback | null | undefined, ...inputArguments: StreamSafeCallbackArgument[]): void {
        if (!callback) return;
        try {
            const result = callback(...inputArguments);
            result?.catch((error) => errorHandler.error(MODULE, 'Transport handler failed', ensureError(error)));
        } catch (error) {
            errorHandler.error(MODULE, 'Transport handler failed', ensureError(error));
        }
    }

    acquireInterest(resourceName: string): string | null {
        this.#requireActive();
        const result = this.#interests.acquire(resourceName);
        if (result.changed) this.#syncOwned('Live resource interest sync');
        return result.token;
    }

    acquireChatPresentationInterest(conversationId: string): string | null {
        this.#requireActive();
        const result = this.#interests.acquireChatPresentation(conversationId);
        if (result.changed) {
            this.#interests.cancelSuperseded();
            this.#syncOwned('Chat presentation interest sync');
        }
        return result.token;
    }

    updateChatPresentationInterest(token: string | null, conversationId: string): void {
        this.#requireActive();
        if (this.#interests.updateChatPresentation(token, conversationId)) {
            this.#interests.cancelSuperseded();
            this.#syncOwned('Chat presentation interest update sync');
        }
    }

    async waitForChatPresentationInterest(token: string, conversationId: string): Promise<void> {
        this.#requireActive();
        const controller = new AbortController();
        try {
            await withTimeout(this.#interests.waitForChatPresentation(token, conversationId, controller.signal), {
                timeoutMs: CONNECTION_WAIT_TIMEOUT_MS,
                timeoutMessage: 'Chat presentation interest acknowledgement timed out.'
            });
        } finally {
            controller.abort();
        }
    }

    async waitForResourceInterest(name: string, signal: AbortSignal): Promise<void> {
        this.#requireActive();
        await this.#interests.waitForResource(name, signal);
    }

    releaseInterest(token: string | null): void {
        this.#requireActive();
        if (this.#interests.release(token)) {
            this.#interests.cancelSuperseded();
            this.#syncOwned('Live resource interest release sync');
        }
    }

    async syncInterests(): Promise<void> {
        this.#requireActive();
        if (!this.#webSocket?.isConnected()) return;
        await this.#webSocket.sendMessage(this.#interests.buildMessage(), { waitForConnection: false });
    }

    #syncOwned(label: string): void {
        this.syncInterests().catch((error) => errorHandler.warn(MODULE, label, ensureError(error)));
    }

    createSnapshotFetcher(resourceName: string, parameters: JsonObject | null = null): (options?: { signal?: AbortSignal | undefined }) => Promise<JsonValue | null> {
        return async (options = {}) => {
            const webSocket = this.ensureInitialized();
            if (!webSocket) throw new Error('WebSocket client is unavailable');
            webSocket.connect();
            await webSocket.waitForConnection(undefined, { signal: options.signal });
            const snapshot = await webSocket.requestSnapshot(resourceName, parameters, { signal: options.signal });
            if (snapshot === null) throw new Error(`WebSocket snapshot unavailable: ${resourceName}`);
            if (snapshot.resource !== resourceName) throw new Error(`WebSocket snapshot resource mismatch for ${resourceName}`);
            return snapshot.data;
        };
    }

    streamLogs(sourceName: string, handlers: StreamLogHandlers, options: LogStreamOptions = {}): { unsubscribe: () => void; close: () => void; abort: () => void; detach: () => void } {
        const webSocket = this.ensureInitialized();
        if (!webSocket) throw new Error('WebSocket client is unavailable');
        const streamOptions: StreamLogsOptions = {
            module: MODULE,
            ws: webSocket,
            source: resolveLogSource(sourceName),
            handlers: isObject(handlers) ? handlers : {},
            safe: (callback, ...inputArguments) => this.#safe(callback, ...inputArguments)
        };
        if (options.minimumLevel !== undefined) streamOptions.minimumLevel = options.minimumLevel;
        if (typeof options.historyLimit === 'number') streamOptions.historyLimit = options.historyLimit;
        return streamLogs(streamOptions);
    }

    reset(): void {
        this.#requireActive();
        if (this.#eventUnsubscribe) this.#safe(this.#eventUnsubscribe);
        if (this.#connectedUnsubscribe) this.#safe(this.#connectedUnsubscribe);
        this.#eventUnsubscribe = null;
        this.#connectedUnsubscribe = null;
        this.#webSocket = null;
        this.#connectedEpoch = null;
        this.#interests.disconnect('chat-presentation-interest-transport-reset');
    }

    dispose(): void {
        if (this.#disposed) return;
        this.#disposed = true;
        if (this.#eventUnsubscribe) this.#safe(this.#eventUnsubscribe);
        if (this.#connectedUnsubscribe) this.#safe(this.#connectedUnsubscribe);
        this.#eventUnsubscribe = null;
        this.#connectedUnsubscribe = null;
        this.#webSocket = null;
        this.#connectedEpoch = null;
        this.#eventListeners.clear();
        this.#connectedListeners.clear();
        this.#interests.disconnect('chat-presentation-interest-disposed');
        this.#interests.clear();
    }

    #requireActive(): void {
        if (this.#disposed) throw new LifecycleCancellationError('Stream transport is disposed', 'stream-transport-disposed');
    }
}

export { StreamTransport };
export type { LogStreamOptions, StreamConnectedListener, StreamEventListener };
