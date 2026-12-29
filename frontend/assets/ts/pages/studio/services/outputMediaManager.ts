/* SoAI - Studio output bytes as cached object URLs [frontend/assets/ts/pages/studio/services/outputMediaManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError } from '@core/apiError.ts';
import { resolveApiErrorMessage } from '@core/api/errorPayloads.ts';
import { i18n } from '@core/i18n/index.ts';
import { BufferedApiResponse } from '@core/api/bufferedResponse.ts';
import { raceWithAbortSignal } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';

const CACHE_LIMIT = 160;
const CACHE_BYTE_LIMIT = 128 * 1024 * 1024;
const NOT_FOUND = 404;

type StudioOutputMediaResult = { type: 'ready'; url: string; response: BufferedApiResponse } | { type: 'missing'; reason: 'not-found' } | { type: 'failed'; error: Error } | { type: 'superseded' };
type StudioOutputMediaEntry = { url: string; response: BufferedApiResponse; consumers: number };
type PendingOutput = { controller: AbortController; promise: Promise<StudioOutputMediaResult>; consumers: number };

const studioMediaErrorMessage = (error: Error | null): string => (error instanceof APIError && error.status > 0 ? resolveApiErrorMessage(error) : null) ?? i18n.t('studio.viewer.loadFailed');

const mediaKey = (taskId: string, index: number): string => `${taskId}#${String(index)}`;

class StudioOutputMedia {
    readonly #entries = new Map<string, StudioOutputMediaEntry>();
    readonly #pending = new Map<string, PendingOutput>();
    #bytes = 0;

    #readCached(key: string): StudioOutputMediaEntry | null {
        const entry = this.#entries.get(key);
        if (entry === undefined) return null;
        this.#entries.delete(key);
        this.#entries.set(key, entry);
        return entry;
    }

    cached(taskId: string, index: number): string | null {
        return this.#readCached(mediaKey(taskId, index))?.url ?? null;
    }

    owns(taskId: string, index: number, response: BufferedApiResponse): boolean {
        return this.#entries.get(mediaKey(taskId, index))?.response === response;
    }

    async load(host: Pick<StudioPageHost, 'api' | 'signal'>, taskId: string, index: number): Promise<StudioOutputMediaResult> {
        const ownerSignal = host.signal();
        if (ownerSignal.aborted) return { type: 'superseded' };
        const key = mediaKey(taskId, index);
        const cached = this.#readCached(key);
        if (cached !== null) return { type: 'ready', ...cached };
        const current = this.#pending.get(key);
        const pending = current !== undefined && !current.controller.signal.aborted ? current : this.#start(host, taskId, index, key);
        pending.consumers += 1;
        try {
            return await raceWithAbortSignal(pending.promise, ownerSignal);
        } catch (error) {
            if (ownerSignal.aborted) return { type: 'superseded' };
            throw ensureError(error);
        } finally {
            pending.consumers -= 1;
            if (pending.consumers === 0 && this.#pending.get(key) === pending) pending.controller.abort();
        }
    }

    #start(host: Pick<StudioPageHost, 'api'>, taskId: string, index: number, key: string): PendingOutput {
        const controller = new AbortController();
        const promise = this.#fetch(host, taskId, index, controller.signal).finally(() => {
            if (this.#pending.get(key) === pending) this.#pending.delete(key);
        });
        const pending = { controller, promise, consumers: 0 };
        this.#pending.set(key, pending);
        return pending;
    }

    retain(taskId: string, index: number, url: string): (() => void) | null {
        const key = mediaKey(taskId, index);
        const entry = this.#entries.get(key);
        if (entry?.url !== url) return null;
        entry.consumers += 1;
        let retained = true;
        return () => {
            if (!retained) return;
            retained = false;
            entry.consumers -= 1;
            if (entry.consumers === 0 && this.#entries.get(key) !== entry) URL.revokeObjectURL(entry.url);
        };
    }

    async #fetch(host: Pick<StudioPageHost, 'api'>, taskId: string, index: number, signal: AbortSignal): Promise<StudioOutputMediaResult> {
        const key = mediaKey(taskId, index);
        try {
            const response = await host.api.studio.output(taskId, index, { signal });
            if (signal.aborted) return { type: 'superseded' };
            const blob = await response.blob();
            if (signal.aborted) return { type: 'superseded' };
            const url = URL.createObjectURL(blob);
            const bufferedResponse = new BufferedApiResponse(response, blob);
            this.#entries.set(key, { url, response: bufferedResponse, consumers: 0 });
            this.#bytes += blob.size;
            this.#evict();
            return { type: 'ready', url, response: bufferedResponse };
        } catch (error) {
            if (signal.aborted) return { type: 'superseded' };
            const runtimeError = ensureError(error);
            if (runtimeError instanceof APIError && runtimeError.status === NOT_FOUND) return { type: 'missing', reason: 'not-found' };
            return { type: 'failed', error: runtimeError };
        }
    }

    forgetOutput(taskId: string, index: number, url: string): void {
        const key = mediaKey(taskId, index);
        if (this.#entries.get(key)?.url === url) this.#release(key);
    }

    forget(taskId: string): void {
        const prefix = `${taskId}#`;
        for (const [key, request] of this.#pending) {
            if (!key.startsWith(prefix)) continue;
            request.controller.abort();
            this.#pending.delete(key);
        }
        for (const key of this.#entries.keys()) if (key.startsWith(prefix)) this.#release(key);
    }

    #release(key: string): void {
        const entry = this.#entries.get(key);
        if (entry === undefined) return;
        this.#entries.delete(key);
        this.#bytes -= entry.response.body.size;
        if (entry.consumers === 0) URL.revokeObjectURL(entry.url);
    }

    #evict(): void {
        while (this.#entries.size > CACHE_LIMIT || (this.#entries.size > 1 && this.#bytes > CACHE_BYTE_LIMIT)) {
            const oldest = this.#entries.keys().next();
            if (oldest.done === true) return;
            this.#release(oldest.value);
        }
    }

    clear(): void {
        for (const request of this.#pending.values()) request.controller.abort();
        for (const key of this.#entries.keys()) this.#release(key);
        this.#pending.clear();
    }
}

export { StudioOutputMedia, studioMediaErrorMessage };
export type { StudioOutputMediaResult };
