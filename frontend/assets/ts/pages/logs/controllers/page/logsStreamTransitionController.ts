/* SoAI - Prepared Logs targets with exact activation and commit ownership [frontend/assets/ts/pages/logs/controllers/page/logsStreamTransitionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import type { LogLevel } from '@core/logvalidation/severity.ts';
import { shouldPresentTerminalLogFailure, type LogStreamEvent } from '@features/logging/public.ts';
import type { LogStreamService } from '@pages/logs/types.ts';

interface LogsTarget {
    source: string;
    minimumLevel: LogLevel | null;
    lineLimit: number;
}

interface LogsActivation {
    target: LogsTarget;
    controller: AbortController;
    unsubscribe: (() => void) | null;
}

interface LogsTransitionHost {
    stream: LogStreamService;
    commit(target: LogsTarget): void;
    handlePayload(payload: LogStreamEvent): void;
    acceptPolicy(payload: Extract<LogStreamEvent, { type: 'policy' }>): boolean;
    setPending(pending: boolean): void;
    failed(previous: LogsTarget | null, code?: string, traceId?: string): void;
    withdraw(): void;
}

class LogsStreamTransition {
    readonly #host: LogsTransitionHost;
    readonly #sequence = new SequenceToken();
    #committed: LogsActivation | null = null;
    #pending: LogsActivation | null = null;

    constructor(host: LogsTransitionHost) {
        this.#host = host;
    }

    prepare(target: LogsTarget): void {
        const token = this.#sequence.next();
        this.#release(this.#pending);
        const activation: LogsActivation = { target, controller: new AbortController(), unsubscribe: null };
        this.#pending = activation;
        this.#host.setPending(true);
        try {
            const unsubscribe = this.#host.stream.subscribe(
                (payload) => {
                    if (activation.controller.signal.aborted) return;
                    if (this.#committed === activation) {
                        if (payload.type === 'policy' && !this.#host.acceptPolicy(payload)) return;
                        this.#host.handlePayload(payload);
                        if (shouldPresentTerminalLogFailure(payload)) this.#host.failed(null, payload.code, payload.traceId);
                        return;
                    }
                    if (this.#pending !== activation || !this.#sequence.isActive(token)) return;
                    if (payload.type === 'policy') {
                        if (this.#host.acceptPolicy(payload)) this.#host.handlePayload(payload);
                        return;
                    }
                    if (payload.type === 'history') {
                        this.#host.commit(target);
                        this.#host.handlePayload(payload);
                        this.#release(this.#committed);
                        this.#committed = activation;
                        this.#pending = null;
                        this.#host.setPending(false);
                    } else if (payload.type === 'connection' && payload.status === 'error') {
                        if (!this.#committed && !shouldPresentTerminalLogFailure(payload)) {
                            this.#host.handlePayload(payload);
                            return;
                        }
                        this.#pending = null;
                        this.#release(activation);
                        this.#host.setPending(false);
                        if (!this.#committed) this.#host.handlePayload(payload);
                        this.#host.failed(this.#committed?.target ?? null, payload.code, payload.traceId);
                    }
                },
                { source: target.source, minimumLevel: target.minimumLevel, replayLimit: target.lineLimit }
            );
            activation.unsubscribe = unsubscribe;
            if (activation.controller.signal.aborted) unsubscribe();
        } catch (error) {
            this.#release(activation);
            if (this.#pending === activation && this.#sequence.isActive(token)) {
                this.#pending = null;
                this.#host.setPending(false);
                this.#host.failed(this.#committed?.target ?? null);
            }
            throw error;
        }
    }

    withdraw(): void {
        this.#sequence.invalidate();
        const pending = this.#pending;
        const committed = this.#committed;
        this.#pending = null;
        this.#committed = null;
        this.#release(pending);
        this.#release(committed);
        this.#host.setPending(false);
        this.#host.withdraw();
    }

    #release(activation: LogsActivation | null): void {
        if (!activation) return;
        activation.controller.abort();
        activation.unsubscribe?.();
        activation.unsubscribe = null;
    }
}

export { LogsStreamTransition };
export type { LogsTarget };
