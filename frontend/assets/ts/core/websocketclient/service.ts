/* SoAI - Shared frontend WebSocket client service [frontend/assets/ts/core/websocketclient/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CONNECTION_WAIT_TIMEOUT_MS } from '@core/websocketclient/constants.ts';
import { SnapshotError, SnapshotProtocolError } from '@core/websocketclient/snapshotManager.ts';
import { WebSocketClient } from '@core/websocketclient/WebSocketClient.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import type { EventCallback, SnapshotRequestOptions, SnapshotResponseEnvelope, WaitForConnectionOptions } from '@core/websocketclient/types.ts';

let websocketClientInstance: WebSocketClient | null = null;
const getWebSocketClient = (): WebSocketClient => {
    if (!websocketClientInstance) {
        websocketClientInstance = new WebSocketClient();
    }
    return websocketClientInstance;
};
const isCurrentWebSocketClient = (client: Pick<WebSocketClient, 'connectionEpoch'>): boolean => websocketClientInstance === client;
const destroyWebSocketClient = (): void => {
    const retiring = websocketClientInstance;
    websocketClientInstance = null;
    retiring?.destroy();
};
const requestWebSocketSnapshot = (resourceName: string, parameters: JsonObject | null = null, options: SnapshotRequestOptions = {}): Promise<SnapshotResponseEnvelope> => getWebSocketClient().requestSnapshot(resourceName, parameters, options);

const subscribeWebSocketEvent = (eventType: string, callback: EventCallback): (() => void) => getWebSocketClient().subscribe(eventType, callback);

const connectWebSocket = (): void => {
    getWebSocketClient().connect();
};

const waitForWebSocketConnection = (timeoutMs: number = CONNECTION_WAIT_TIMEOUT_MS, options: WaitForConnectionOptions = {}): Promise<void> => getWebSocketClient().waitForConnection(timeoutMs, options);

const sendWebSocketMessage = (payload: JsonObject, options: { waitForConnection?: boolean; timeoutMs?: number; signal?: AbortSignal } = {}): Promise<void> => getWebSocketClient().sendMessage(payload, options);

export { WebSocketClient, connectWebSocket, getWebSocketClient, isCurrentWebSocketClient, requestWebSocketSnapshot, sendWebSocketMessage, subscribeWebSocketEvent, waitForWebSocketConnection, destroyWebSocketClient, SnapshotError, SnapshotProtocolError };
