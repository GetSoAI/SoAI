/* SoAI - Chat token counter stream controller [frontend/assets/ts/pages/chat/widgets/tokencounter/TokenCounterStreamController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ResourceTracker } from '@core/resourcetracker/service.ts';
import type { ChatTurnAdmissionStreamIdentity, StreamUpdate } from '@features/chat/public.ts';
import type { TokenCounterHost, TokenCounterMode } from '@pages/chat/widgets/tokencounter/contracts.ts';
import { normalizeTokenCounterId } from '@pages/chat/widgets/tokencounter/guards.ts';
import type { TokenCounterUsageRateTracker } from '@pages/chat/widgets/tokencounter/tokenCounterUsageRateTracker.ts';

const TOKEN_COUNTER_STREAM_RENDER_INTERVAL_MS = 250;

type StreamIdentity = ChatTurnAdmissionStreamIdentity;

const buildUpdateIdentity = (update: StreamUpdate): StreamIdentity => ({
    requestId: update.requestId,
    assistantTimestamp: update.assistantTimestamp,
    assistantTurnTimestamp: update.assistantTurnTimestamp,
    modelVariantIndex: update.modelVariantIndex
});

const identitiesMatch = (left: StreamIdentity | null, right: StreamIdentity | null): boolean => {
    if (left === null || right === null) {
        return false;
    }
    return left.requestId === right.requestId && left.assistantTimestamp === right.assistantTimestamp && left.assistantTurnTimestamp === right.assistantTurnTimestamp && left.modelVariantIndex === right.modelVariantIndex;
};

const isTerminalStreamUpdate = (update: StreamUpdate): boolean => update.status === 'complete' || update.status === 'cancelled' || update.status === 'error';

class TokenCounterStreamController {
    readonly #host: TokenCounterHost;
    readonly #usageTracker: TokenCounterUsageRateTracker;
    readonly #getActiveConversationId: () => string | null;
    readonly #getMode: () => TokenCounterMode;
    readonly #render: (reason: string) => void;
    readonly #onStreamStarted: () => void;
    readonly #onStreamTerminal: () => void;
    readonly #resources = new ResourceTracker();
    #boundIdentity: StreamIdentity | null = null;
    #observedIdentity: StreamIdentity | null = null;
    #lastAuthoritativeIdentity: StreamIdentity | null = null;
    #terminalIdentities: StreamIdentity[] = [];
    #renderIntervalId: number | null = null;
    #initialized = false;

    constructor(inputArguments: { host: TokenCounterHost; usageTracker: TokenCounterUsageRateTracker; getActiveConversationId: () => string | null; getMode: () => TokenCounterMode; render: (reason: string) => void; onStreamStarted: () => void; onStreamTerminal: () => void }) {
        this.#host = inputArguments.host;
        this.#usageTracker = inputArguments.usageTracker;
        this.#getActiveConversationId = inputArguments.getActiveConversationId;
        this.#getMode = inputArguments.getMode;
        this.#render = inputArguments.render;
        this.#onStreamStarted = inputArguments.onStreamStarted;
        this.#onStreamTerminal = inputArguments.onStreamTerminal;
    }

    initialize(): void {
        if (this.#initialized) {
            return;
        }
        this.#initialized = true;
        this.#resources.track(this.#host.subscribeTokenCounterStreamUpdates((update) => this.#handleStreamUpdate(update)));
    }

    replayActiveStream(): void {
        if (!this.#initialized) {
            return;
        }
        this.#resources.cleanup();
        this.#stopRenderTicker();
        this.#initialized = false;
        this.initialize();
    }

    reset(): void {
        this.#boundIdentity = null;
        this.#observedIdentity = null;
        this.#lastAuthoritativeIdentity = null;
        this.#terminalIdentities = [];
        this.#usageTracker.resetStreamTracking();
        this.#stopRenderTicker();
    }

    dispose(): void {
        this.#resources.cleanup();
        this.#initialized = false;
        this.reset();
    }

    #handleStreamUpdate(update: StreamUpdate): void {
        if (!this.#host.isTokenCounterInputActionEnabled()) {
            this.reset();
            return;
        }
        const activeConversationId = this.#getActiveConversationId();
        const updateConversationId = normalizeTokenCounterId(update.conversationId);
        if (activeConversationId === null || updateConversationId !== activeConversationId) {
            return;
        }
        const updateIdentity = buildUpdateIdentity(update);
        const authoritativeIdentity = this.#host.getTokenCounterStreamIdentity(activeConversationId);
        if (authoritativeIdentity !== null) {
            this.#lastAuthoritativeIdentity = authoritativeIdentity;
            if (identitiesMatch(authoritativeIdentity, updateIdentity)) {
                this.#observedIdentity = updateIdentity;
            } else if (this.#observedIdentity !== null && !identitiesMatch(this.#observedIdentity, authoritativeIdentity)) {
                this.#observedIdentity = null;
            }
        }
        const terminal = isTerminalStreamUpdate(update);
        if (!terminal && (update.status !== 'streaming' || update.countsAsStreaming !== true)) {
            return;
        }
        const matchingKnownTerminal = terminal && authoritativeIdentity === null && identitiesMatch(this.#lastAuthoritativeIdentity, updateIdentity) && (identitiesMatch(this.#boundIdentity, updateIdentity) || identitiesMatch(this.#observedIdentity, updateIdentity));
        if (!identitiesMatch(authoritativeIdentity, updateIdentity) && !matchingKnownTerminal) {
            return;
        }
        if (!this.#canAcceptIdentity(updateIdentity)) {
            return;
        }
        if (update.mutation.type === 'token-rate' && update.tokenRate === undefined) {
            this.#usageTracker.invalidateTokenRate();
            this.#render('streamTokenRateUnavailable');
        }
        if (update.tokenRate !== undefined && update.tokenRateReceivedAtMs !== undefined && this.#usageTracker.applyTokenRateSnapshot(update.tokenRate, update.tokenRateReceivedAtMs)) {
            this.#startRenderTicker();
            this.#render('streamTokenRate');
        }
        if (update.usagePreview !== null) {
            const applied = this.#usageTracker.applyStreamUsageSnapshot(update.usagePreview);
            if (applied) {
                this.#startRenderTicker();
                this.#render('streamTokenUsage');
            }
        }
        if (terminal) {
            this.#usageTracker.completeActiveStream();
            this.#terminalIdentities.push(updateIdentity);
            this.#boundIdentity = null;
            this.#observedIdentity = null;
            this.#stopRenderTicker();
            this.#render('streamTerminal');
            this.#onStreamTerminal();
        }
    }

    #canAcceptIdentity(updateIdentity: StreamIdentity): boolean {
        if (this.#terminalIdentities.some((identity) => identitiesMatch(identity, updateIdentity))) {
            return false;
        }
        if (identitiesMatch(this.#boundIdentity, updateIdentity)) {
            return true;
        }
        if (this.#boundIdentity !== null) {
            this.#terminalIdentities.push(this.#boundIdentity);
            this.#usageTracker.clearUsage();
        }
        this.#boundIdentity = updateIdentity;
        this.#observedIdentity = null;
        this.#usageTracker.beginActiveStream();
        this.#onStreamStarted();
        this.#render('streamStarted');
        return true;
    }

    #startRenderTicker(): void {
        if (this.#renderIntervalId !== null) {
            return;
        }
        this.#renderIntervalId = this.#resources.setInterval(() => {
            if (this.#boundIdentity === null || !this.#host.isTokenCounterInputActionEnabled() || this.#getMode() === 'inactive') {
                this.#stopRenderTicker();
                return;
            }
            this.#render('streamTicker');
        }, TOKEN_COUNTER_STREAM_RENDER_INTERVAL_MS);
    }

    #stopRenderTicker(): void {
        if (this.#renderIntervalId === null) {
            return;
        }
        this.#resources.clearInterval(this.#renderIntervalId);
        this.#renderIntervalId = null;
    }
}

export { TokenCounterStreamController };
