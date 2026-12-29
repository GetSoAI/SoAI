/* SoAI - Chat page token counter usage rate tracker [frontend/assets/ts/pages/chat/widgets/tokencounter/tokenCounterUsageRateTracker.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ChatTokenRateSnapshot } from '@core/api/contracts/chatTokenRateContracts.ts';
import { monotonicMs } from '@core/time/clock.ts';
import type { TokenUsageSnapshot } from '@core/api/contracts/tokenUsageContracts.ts';

class TokenCounterUsageRateTracker {
    #lastTokenUsage: TokenUsageSnapshot | null = null;
    #steeringPreview: TokenUsageSnapshot | null = null;
    #activeStreamRevision: number | null = null;
    #streamActive = false;
    #tokenRate: ChatTokenRateSnapshot | null = null;
    #tokenRateReceivedAtMs = 0;

    get isStreamActive(): boolean {
        return this.#streamActive;
    }

    clearUsage(): void {
        this.clearSteeringPreview();
        this.#lastTokenUsage = null;
    }

    clearSteeringPreview(): void {
        this.#steeringPreview = null;
    }

    getSteeringPreview(): TokenUsageSnapshot | null {
        return this.#steeringPreview;
    }

    setSteeringPreview(usage: TokenUsageSnapshot): boolean {
        if (!this.#streamActive) return false;
        this.#steeringPreview = usage;
        return true;
    }

    resetStreamTracking(): void {
        this.clearSteeringPreview();
        this.#tokenRate = null;
        this.#activeStreamRevision = null;
        this.#streamActive = false;
    }

    beginActiveStream(): void {
        this.clearSteeringPreview();
        this.#streamActive = true;
        this.#tokenRate = null;
        this.#activeStreamRevision = null;
    }

    setPromptUsageSnapshot(usage: TokenUsageSnapshot): boolean {
        if (this.#streamActive || this.#activeStreamRevision !== null) {
            return false;
        }
        this.#lastTokenUsage = usage;
        return true;
    }

    applyStreamUsageSnapshot(usage: TokenUsageSnapshot): boolean {
        if (!this.#streamActive || usage.previewRevision === null) {
            return false;
        }
        if (this.#activeStreamRevision !== null && usage.previewRevision <= this.#activeStreamRevision) {
            return false;
        }
        this.#activeStreamRevision = usage.previewRevision;
        this.#lastTokenUsage = usage;
        return true;
    }

    completeActiveStream(): void {
        this.clearSteeringPreview();
        this.#tokenRate = null;
        this.#activeStreamRevision = null;
        this.#streamActive = false;
    }

    getLastTokenUsage(): TokenUsageSnapshot | null {
        return this.#lastTokenUsage;
    }

    invalidateTokenRate(): void {
        this.#tokenRate = null;
    }

    applyTokenRateSnapshot(snapshot: ChatTokenRateSnapshot, receivedAtMs: number): boolean {
        if (!this.#streamActive) return false;
        if (this.#tokenRate?.measurementId === snapshot.measurementId && snapshot.rateRevision <= this.#tokenRate.rateRevision) return false;
        this.#tokenRate = snapshot;
        this.#tokenRateReceivedAtMs = receivedAtMs;
        return true;
    }

    resolveTokensPerSecond(): number | null {
        if (!this.#streamActive) return 0;
        if (this.#tokenRate === null || monotonicMs() - this.#tokenRateReceivedAtMs > 3000) return null;
        return this.#tokenRate.deliveredRate5s;
    }
}

export { TokenCounterUsageRateTracker };
