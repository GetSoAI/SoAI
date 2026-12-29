/* SoAI - Create-only edited image upload and response reconciliation [frontend/assets/ts/core/fileexplorerbrowser/editedImageUpload.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createAbortScope } from '@core/api/abortScope.ts';
import { APIError } from '@core/apiError.ts';
import type { BufferedApiResponse } from '@core/api/bufferedResponse.ts';
import type { FileExplorerUploadResponse } from '@core/api/contracts/fileExplorerContractTypes.ts';
import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { basenameVirtualPath, joinVirtualPath, parentVirtualPath, toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { minutesToMs, secondsToMs } from '@core/time/durations.ts';

const MAX_COPY_NAMES = 32;
const COMPARE_CHUNK_BYTES = 1024 * 1024;
const SAVE_DEADLINE_MS = minutesToMs(15);
const COPY_PROBE_DEADLINE_MS = secondsToMs(1);
const FILE_NAME_BYTES = 255;

type EditedImageUploadTransport = Readonly<{
    upload: (file: File, directory: string, signal: AbortSignal) => Promise<FileExplorerUploadResponse>;
    metadata: (path: string, signal: AbortSignal) => Promise<{ isDirectory: boolean }>;
    download: (path: string, signal: AbortSignal) => Promise<BufferedApiResponse>;
}>;

type Reconciliation = Readonly<{ type: 'match' | 'occupied' }> | Readonly<{ type: 'missing' | 'unavailable'; error: Error }>;

type PendingCopy = Readonly<{ path: string; index: number; blob: Blob }>;
type CopyProbe = 'missing' | 'file' | 'directory' | 'timed-out';

const editedCopySuffix = (index: number): string => `-edited${index === 0 ? '' : `-${index + 1}`}.png`;

const fitCopyStem = (filename: string): string => {
    const stem = filename.replace(/\.[^.]+$/u, '') || filename;
    const encoder = new TextEncoder();
    const available = FILE_NAME_BYTES - editedCopySuffix(MAX_COPY_NAMES - 1).length;
    let result = '';
    let bytes = 0;
    for (const character of stem) {
        bytes += encoder.encode(character).byteLength;
        if (bytes > available) break;
        result += character;
    }
    return result;
};

class EditedImageUploadError extends Error {
    readonly type: 'unconfirmed' | 'names-exhausted';

    constructor(type: EditedImageUploadError['type'], cause?: Error) {
        super(type, { cause });
        this.type = type;
    }
}

const sameImageBytes = async (first: Blob, second: Blob, signal: AbortSignal): Promise<boolean> => {
    if (first.size !== second.size) return false;
    if (first === second) return true;
    for (let start = 0; start < first.size; start += COMPARE_CHUNK_BYTES) {
        throwIfAborted(signal);
        const end = start + COMPARE_CHUNK_BYTES;
        const [firstBytes, secondBytes] = await Promise.all([first.slice(start, end).arrayBuffer(), second.slice(start, end).arrayBuffer()]);
        const other = new Uint8Array(secondBytes);
        if (!new Uint8Array(firstBytes).every((value, index) => value === other[index])) return false;
    }
    throwIfAborted(signal);
    return true;
};

const isNameCollision = (error: Error): boolean => error instanceof APIError && error.code === 'file_destination_exists';

const isDefiniteFailure = (error: Error): boolean => error instanceof APIError && error.status >= 400 && error.status < 500 && error.status !== 408 && error.status !== 499 && error.code !== 'file_publication_uncertain' && error.code !== 'file_cleanup_incomplete';

class EditedImageUpload {
    readonly #transport: EditedImageUploadTransport;
    readonly #directory: string;
    readonly #stem: string;
    #pending: PendingCopy | null = null;
    #saving = false;

    constructor(transport: EditedImageUploadTransport, sourcePath: string) {
        this.#transport = transport;
        this.#directory = parentVirtualPath(sourcePath);
        this.#stem = fitCopyStem(basenameVirtualPath(sourcePath));
    }

    async save(blob: Blob, signal: AbortSignal): Promise<string> {
        if (this.#saving) throw new Error('Edited image upload is active');
        this.#saving = true;
        const scope = createAbortScope(signal, SAVE_DEADLINE_MS);
        try {
            return await this.#save(blob, scope.signal);
        } catch (failure) {
            const error = ensureError(failure);
            if (scope.timeoutTriggered) throw new EditedImageUploadError('unconfirmed', error);
            throw error;
        } finally {
            scope.cleanup();
            this.#saving = false;
        }
    }

    async #save(blob: Blob, signal: AbortSignal): Promise<string> {
        throwIfAborted(signal);
        const previous = this.#pending;
        let start = previous?.index ?? 0;
        let probeNames = true;
        const sameDraft = previous !== null && (await sameImageBytes(previous.blob, blob, signal));
        if (previous) {
            let occupied: boolean;
            if (sameDraft) {
                const comparison = await this.#reconcile(previous.path, previous.blob, signal);
                if (comparison.type === 'match') return this.#confirm(previous.path);
                if (comparison.type === 'unavailable') throw new EditedImageUploadError('unconfirmed', comparison.error);
                occupied = comparison.type === 'occupied';
            } else {
                const probe = await this.#probe(previous.path, signal);
                occupied = probe === 'file' || probe === 'directory';
                probeNames = probe !== 'timed-out';
            }
            if (occupied) {
                this.#pending = null;
                start += 1;
            }
        }

        for (let index = start; index < MAX_COPY_NAMES; index += 1) {
            throwIfAborted(signal);
            const name = `${this.#stem}${editedCopySuffix(index)}`;
            const path = joinVirtualPath(this.#directory, name);
            const pendingAtPath = this.#pending;
            if (pendingAtPath === null && probeNames) {
                const probe = await this.#probe(path, signal);
                if (probe === 'file' || probe === 'directory') continue;
                probeNames = probe !== 'timed-out';
            }
            const file = new File([blob], name, { type: 'image/png' });
            try {
                const response = await this.#transport.upload(file, this.#directory, signal);
                throwIfAborted(signal);
                if (toVirtualPath(response.path) !== path || response.size !== file.size) throw new Error('Edited image upload returned a mismatched receipt');
                return this.#confirm(path);
            } catch (failure) {
                const error = ensureError(failure);
                if (isNameCollision(error)) {
                    if (!pendingAtPath) continue;
                    if (!sameDraft) {
                        this.#pending = null;
                        continue;
                    }
                    const comparison = await this.#reconcile(path, pendingAtPath.blob, signal);
                    if (comparison.type === 'match') return this.#confirm(path);
                    if (comparison.type === 'occupied') {
                        this.#pending = null;
                        continue;
                    }
                    throw new EditedImageUploadError('unconfirmed', comparison.type === 'unavailable' ? comparison.error : error);
                }
                if (isDefiniteFailure(error)) throw error;
                this.#pending = { path, index, blob };
                if (signal.aborted) throw error;
                const comparison = await this.#reconcile(path, blob, signal);
                if (comparison.type === 'match') return this.#confirm(path);
                throw new EditedImageUploadError('unconfirmed', comparison.type === 'unavailable' ? comparison.error : error);
            }
        }
        throw new EditedImageUploadError('names-exhausted');
    }

    async #probe(path: string, signal: AbortSignal): Promise<CopyProbe> {
        const scope = createAbortScope(signal, COPY_PROBE_DEADLINE_MS);
        try {
            const metadata = await raceWithAbortSignal(this.#transport.metadata(path, scope.signal), scope.signal);
            throwIfAborted(signal);
            return metadata.isDirectory ? 'directory' : 'file';
        } catch (failure) {
            const error = ensureError(failure);
            if (signal.aborted) throw error;
            if (scope.timeoutTriggered) return 'timed-out';
            if (error instanceof APIError && error.status === 404) return 'missing';
            throw error;
        } finally {
            scope.cleanup();
        }
    }

    async #reconcile(path: string, blob: Blob, signal: AbortSignal): Promise<Reconciliation> {
        try {
            const probe = await this.#probe(path, signal);
            if (probe === 'directory') return { type: 'occupied' };
            if (probe === 'timed-out') return { type: 'unavailable', error: new Error('Edited copy metadata probe timed out') };
            const response = await this.#transport.download(path, signal);
            throwIfAborted(signal);
            return { type: (await sameImageBytes(blob, response.body, signal)) ? 'match' : 'occupied' };
        } catch (failure) {
            const error = ensureError(failure);
            if (signal.aborted) throw error;
            if (error instanceof APIError && error.status === 404) return { type: 'missing', error: error };
            return { type: 'unavailable', error: error };
        }
    }

    #confirm(path: string): string {
        this.#pending = null;
        return path;
    }
}

export { EditedImageUpload, EditedImageUploadError };
export type { EditedImageUploadTransport };
