/* SoAI - Shared concurrency async once [frontend/assets/ts/core/concurrency/AsyncOnce.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';

class AsyncOnceGuard<T> {
    #starting = false;
    #disposed: boolean = false;
    #promise: Promise<T> | null = null;

    run(operation: () => Promise<T>): Promise<T> {
        if (this.#disposed) {
            return Promise.reject(new Error('AsyncOnceGuard cannot run after disposal.'));
        }
        const existing = this.#promise;
        if (existing) {
            return existing;
        }
        if (this.#starting) return Promise.reject(new Error('AsyncOnceGuard cannot start recursively.'));
        this.#starting = true;
        let inFlight: Promise<T>;
        try {
            inFlight = operation();
        } catch (error) {
            return Promise.reject(ensureError(error));
        } finally {
            this.#starting = false;
        }
        const guarded = inFlight.catch((error) => {
            if (this.#promise === guarded) {
                this.#promise = null;
            }
            throw error;
        });
        this.#promise = guarded;
        return guarded;
    }

    dispose(): void {
        this.#disposed = true;
    }

    isDisposed(): boolean {
        return this.#disposed;
    }
}

export { AsyncOnceGuard };
