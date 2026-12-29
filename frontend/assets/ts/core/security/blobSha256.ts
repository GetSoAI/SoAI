/* SoAI - Bounded SHA-256 digests for browser blobs [frontend/assets/ts/core/security/blobSha256.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { TIMEOUTS } from '@core/constants.ts';
import { raceWithAbortSignal, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { withAbortableTimeout } from '@core/primitives/withAbortableTimeout.ts';
import { createDeferred } from '@core/runtime/deferred.ts';
import { WorkerSession } from '@core/runtime/WorkerSession.ts';
import Sha256Worker from '@core/security/sha256Worker.ts?worker&inline';

const portableDigest = async (bytes: ArrayBuffer, signal: AbortSignal): Promise<string> => {
    const result = createDeferred<string>();
    const worker = new WorkerSession<{ type: 'digest'; bytes: ArrayBuffer }, string>({
        createWorker: () => new Sha256Worker({ name: 'soai-sha256' }),
        label: 'SHA-256 worker',
        timeoutMs: TIMEOUTS.API_REQUEST,
        decode: (value) => {
            if (typeof value === 'string' && (value === 'ready' || /^[0-9a-f]{64}$/u.test(value))) return value;
            throw new TypeError('Invalid SHA-256 worker result');
        },
        isReady: (message) => message === 'ready',
        onMessage: result.resolve,
        onFailure: (error, wasReady) => {
            if (wasReady) result.reject(error);
        }
    });
    try {
        await raceWithAbortSignal(worker.ready, signal);
        throwIfAborted(signal);
        worker.postMessage({ type: 'digest', bytes }, [bytes]);
        return await raceWithAbortSignal(result.promise, signal);
    } finally {
        worker.dispose();
    }
};

const createBlobSha256 = (): ((blob: Blob, signal: AbortSignal) => Promise<string>) => {
    let tail = Promise.resolve();
    return (blob, signal) =>
        withAbortableTimeout(
            (timeout) =>
                runWithAbortSignalScope([signal, timeout], (active) => {
                    const pending = tail.then(async () => {
                        throwIfAborted(active);
                        const bytes = await blob.arrayBuffer();
                        throwIfAborted(active);
                        if (globalThis.crypto?.subtle === undefined) return await portableDigest(bytes, active);
                        const digest = await globalThis.crypto.subtle.digest('SHA-256', bytes);
                        throwIfAborted(active);
                        return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
                    });
                    tail = pending.then(
                        () => undefined,
                        () => undefined
                    );
                    return raceWithAbortSignal(pending, active);
                }),
            { timeoutMs: TIMEOUTS.API_REQUEST, timeoutMessage: 'SHA-256 computation timed out' }
        );
};

export { createBlobSha256 };
