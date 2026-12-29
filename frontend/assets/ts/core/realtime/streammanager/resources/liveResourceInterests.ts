/* SoAI - Shared realtime live resource interests [frontend/assets/ts/core/realtime/streammanager/resources/liveResourceInterests.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createDeferred, type Deferred } from '@core/runtime/deferred.ts';
import { createAbortError } from '@core/errors/abort.ts';
import { LifecycleCancellationError } from '@core/errors/lifecycleCancellation.ts';
import { PEOPLE_CHAT, MEMORY_LIBRARY, CHAT_PRESETS, STUDIO_PRESETS, HARDWARE, HARDWARE_PROCESSES, METRICS, MODELS_DISCOVERY, MODELS_LAST_USED, PLUGINS_LAST_USED, POWER_OPERATIONS, WEBUI_CHAT_ACTIVITY, WEBUI_CHAT_PRESENTATION } from '@core/realtime/streammanager/resources/ids.ts';
import { arraysEqual } from '@core/primitives/equality.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { isNonNegativeInteger, isString } from '@core/typeGuards.ts';
import { WEBSOCKET_EVENT_TYPES, WEBSOCKET_MESSAGE_TYPES } from '@core/websocketEvents.ts';

type LiveResourceInterestChange = {
    token: string | null;
    changed: boolean;
};

type LiveResourceInterestServerOutcome = { type: 'acknowledged' | 'rejected' | 'forbidden'; resources: string[]; generation: number } | { type: 'ignored'; resources: string[] };

const RESOURCE_INTEREST_REJECTION_REASONS = new Set(['malformed', 'unknown_resource', 'unknown_conversation', 'forbidden', 'stale_generation', 'generation_conflict']);

const isLiveResourceInterest = (resource: string): boolean => resource === PEOPLE_CHAT || resource === MEMORY_LIBRARY || resource === CHAT_PRESETS || resource === STUDIO_PRESETS || resource === METRICS || resource === HARDWARE || resource === HARDWARE_PROCESSES || resource === POWER_OPERATIONS || resource === WEBUI_CHAT_ACTIVITY || resource === WEBUI_CHAT_PRESENTATION || resource === MODELS_LAST_USED || resource === MODELS_DISCOVERY || resource === PLUGINS_LAST_USED;

interface PendingInterestAcknowledgement {
    resource: string;
    token: string | null;
    conversationId: string | null;
    minimumGeneration: number;
    completion: Deferred<void>;
    cleanup(): void;
}

class LiveResourceInterestState {
    readonly #resourceByToken = new Map<string, string>();
    readonly #pending = new Set<PendingInterestAcknowledgement>();
    readonly #deniedResources = new Set<string>();
    #acknowledgedGeneration = -1;
    #generation = 0;
    #sequence = 0;
    #chatPresentationConversationId: string | null = null;

    acquire(resource: string): LiveResourceInterestChange {
        if (!isLiveResourceInterest(resource) || resource === WEBUI_CHAT_PRESENTATION) return { token: null, changed: false };
        const token = `live-resource-${++this.#sequence}`;
        const hadInterest = [...this.#resourceByToken.values()].includes(resource);
        this.#resourceByToken.set(token, resource);
        const changed = !hadInterest;
        if (changed) this.#generation += 1;
        return { token, changed };
    }

    acquireChatPresentation(conversationId: string): LiveResourceInterestChange {
        const normalizedConversationId = conversationId.trim();
        if (!normalizedConversationId || normalizedConversationId !== conversationId || this.#chatPresentationConversationId !== null) {
            return { token: null, changed: false };
        }
        const token = `live-resource-${++this.#sequence}`;
        this.#resourceByToken.set(token, WEBUI_CHAT_PRESENTATION);
        this.#chatPresentationConversationId = normalizedConversationId;
        this.#generation += 1;
        return { token, changed: true };
    }

    updateChatPresentation(token: string | null, conversationId: string): boolean {
        const normalizedConversationId = conversationId.trim();
        if (!token || this.#resourceByToken.get(token) !== WEBUI_CHAT_PRESENTATION || !normalizedConversationId || normalizedConversationId !== conversationId) {
            throw new Error('Invalid chat presentation interest update');
        }
        if (this.#chatPresentationConversationId === normalizedConversationId) return false;
        this.#chatPresentationConversationId = normalizedConversationId;
        if (this.#deniedResources.has(WEBUI_CHAT_PRESENTATION)) return false;
        this.#generation += 1;
        return true;
    }

    chatPresentationGeneration(token: string, conversationId: string): number | null {
        return this.#resourceByToken.get(token) === WEBUI_CHAT_PRESENTATION && this.#chatPresentationConversationId === conversationId ? this.#generation : null;
    }

    release(token: string | null): boolean {
        if (!token) return false;
        const resource = this.#resourceByToken.get(token);
        if (!resource) return false;
        this.#resourceByToken.delete(token);
        if (resource === WEBUI_CHAT_PRESENTATION) {
            this.#chatPresentationConversationId = null;
        }
        if ([...this.#resourceByToken.values()].includes(resource)) return false;
        if (this.#deniedResources.delete(resource)) return false;
        this.#generation += 1;
        return true;
    }

    buildMessage(): JsonObject {
        const resources = this.#resources();
        return {
            type: WEBSOCKET_MESSAGE_TYPES.SET_RESOURCE_INTERESTS,
            generation: this.#generation,
            resources,
            'chat_presentation_conversation_id': this.#selectorFor(resources)
        };
    }

    parseServerEvent(eventType: string, payload: JsonValue): LiveResourceInterestServerOutcome {
        if (!isJsonObject(payload)) throw new Error('Invalid resource interest protocol payload');
        const protocolPayload = eventType === WEBSOCKET_EVENT_TYPES.INVALID_RESOURCE_INTEREST ? this.#readErrorDetails(payload) : payload;
        const generation = protocolPayload['generation'];
        if (!isNonNegativeInteger(generation)) throw new Error('Invalid resource interest protocol generation');
        const demandedResources = this.#resources();
        if (eventType === WEBSOCKET_EVENT_TYPES.RESOURCE_INTERESTS_APPLIED) {
            if (generation < this.#generation) return { type: 'ignored', resources: [] };
            if (generation > this.#generation) throw new Error('Invalid resource interest protocol future generation');
            const resources = this.#readResources(protocolPayload['resources']);
            if (!arraysEqual(resources, demandedResources)) throw new Error('Invalid resource interest protocol acknowledgement resources');
            const selector = this.#readChatPresentationSelector(protocolPayload['chat_presentation_conversation_id'], resources);
            if (selector !== this.#selectorFor(demandedResources)) throw new Error('Invalid resource interest protocol acknowledgement selector');
            return { type: 'acknowledged', resources: [], generation };
        }
        if (eventType !== WEBSOCKET_EVENT_TYPES.INVALID_RESOURCE_INTEREST) throw new Error('Invalid resource interest protocol event type');
        const reason = protocolPayload['reason'];
        if (!isString(reason) || !RESOURCE_INTEREST_REJECTION_REASONS.has(reason)) throw new Error('Invalid resource interest protocol rejection reason');
        const resourcesValue = protocolPayload['resources'];
        const resources = resourcesValue === undefined && reason === 'malformed' ? demandedResources : this.#readResources(resourcesValue);
        if (generation < this.#generation) return { type: 'ignored', resources: [] };
        if (generation > this.#generation) throw new Error('Invalid resource interest protocol future generation');
        if (resources.some((resource) => !demandedResources.includes(resource))) throw new Error('Invalid resource interest protocol rejection resources');
        if (reason === 'forbidden') {
            if (resources.length === 0) throw new Error('Invalid resource interest protocol forbidden resources');
            return { type: 'forbidden', resources, generation };
        }
        return { type: 'rejected', resources, generation };
    }

    acknowledge(generation: number): void {
        this.#acknowledgedGeneration = generation;
        for (const pending of [...this.#pending]) {
            if (generation < pending.minimumGeneration || !this.#ownsPending(pending)) continue;
            this.#settle(pending);
        }
    }

    reject(generation: number, resources?: ReadonlySet<string>): void {
        for (const pending of [...this.#pending]) {
            if (generation >= pending.minimumGeneration && (resources === undefined || resources.has(pending.resource))) this.#settle(pending, new Error('Resource interest was rejected'));
        }
    }

    excludeForbidden(generation: number, resources: readonly string[]): void {
        const denied = new Set(resources);
        for (const resource of denied) this.#deniedResources.add(resource);
        this.#generation += 1;
        this.reject(generation, denied);
    }

    disconnect(reason: string): void {
        this.#acknowledgedGeneration = -1;
        this.#deniedResources.clear();
        for (const pending of [...this.#pending]) this.#settle(pending, new LifecycleCancellationError('Resource interest acknowledgement was cancelled', reason));
    }

    cancelSuperseded(): void {
        for (const pending of [...this.#pending]) {
            if (!this.#ownsPending(pending)) this.#settle(pending, new LifecycleCancellationError('Resource interest was superseded', 'resource-interest-superseded'));
        }
    }

    waitForResource(resource: string, signal: AbortSignal): Promise<void> {
        return this.#wait(resource, null, null, signal);
    }

    waitForChatPresentation(token: string, conversationId: string, signal: AbortSignal): Promise<void> {
        return this.#wait(WEBUI_CHAT_PRESENTATION, token, conversationId, signal);
    }

    #wait(resource: string, token: string | null, conversationId: string | null, signal?: AbortSignal): Promise<void> {
        if (signal?.aborted) return Promise.reject(createAbortError());
        const completion = createDeferred<void>();
        const abort = (): void => this.#settle(pending, createAbortError());
        const pending: PendingInterestAcknowledgement = { resource, token, conversationId, minimumGeneration: this.#generation, completion, cleanup: () => signal?.removeEventListener('abort', abort) };
        if (!this.#ownsPending(pending)) return Promise.reject(new LifecycleCancellationError('Resource interest was superseded', 'resource-interest-superseded'));
        if (this.#deniedResources.has(resource)) return Promise.reject(new Error('Resource interest was rejected'));
        if (this.#acknowledgedGeneration >= this.#generation) return Promise.resolve();
        this.#pending.add(pending);
        signal?.addEventListener('abort', abort, { once: true });
        return completion.promise;
    }

    #ownsPending(pending: PendingInterestAcknowledgement): boolean {
        if (pending.token !== null) return this.chatPresentationGeneration(pending.token, pending.conversationId ?? '') !== null;
        return [...this.#resourceByToken.values()].includes(pending.resource);
    }

    #settle(pending: PendingInterestAcknowledgement, error?: Error): void {
        if (!this.#pending.delete(pending)) return;
        pending.cleanup();
        if (error) pending.completion.reject(error);
        else pending.completion.resolve();
    }

    clear(): void {
        if (this.#resourceByToken.size > 0) this.#generation += 1;
        this.disconnect('resource-interests-cleared');
        this.#resourceByToken.clear();
        this.#chatPresentationConversationId = null;
    }

    #readErrorDetails(payload: JsonObject): JsonObject {
        const error = payload['error'];
        if (!isJsonObject(error) || !isJsonObject(error['details'])) throw new Error('Invalid resource interest protocol error details');
        return error['details'];
    }

    #readResources(value: JsonValue | undefined): string[] {
        if (!Array.isArray(value) || value.some((resource) => !isString(resource) || !resource.trim())) throw new Error('Invalid resource interest protocol resources');
        const resources = [...new Set(value.map((resource) => resource.trim()))].sort((left, right) => left.localeCompare(right, 'en'));
        if (resources.length !== value.length) throw new Error('Invalid resource interest protocol duplicate resources');
        return resources;
    }

    #readChatPresentationSelector(value: JsonValue | undefined, resources: string[]): string | null {
        if (!resources.includes(WEBUI_CHAT_PRESENTATION)) {
            if (value !== null) throw new Error('Invalid resource interest protocol inactive selector');
            return null;
        }
        if (!isString(value) || !value.trim() || value.trim() !== value) throw new Error('Invalid resource interest protocol selector');
        return value;
    }

    #resources(): string[] {
        return [...new Set(this.#resourceByToken.values())].filter((resource) => !this.#deniedResources.has(resource)).sort((left, right) => left.localeCompare(right, 'en'));
    }

    #selectorFor(resources: readonly string[]): string | null {
        return resources.includes(WEBUI_CHAT_PRESENTATION) ? this.#chatPresentationConversationId : null;
    }
}

export { LiveResourceInterestState, isLiveResourceInterest };
export type { LiveResourceInterestServerOutcome };
