/* SoAI - Exclusive configuration operation gate [frontend/assets/ts/core/save/operationGate.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';

class OperationGate<Operation extends string> {
    readonly #diagnosticsModule: string;
    #active: Operation | null = null;
    readonly #listeners = new Set<() => void>();

    constructor(diagnosticsModule: string) {
        this.#diagnosticsModule = diagnosticsModule;
    }

    canAcquire(): boolean {
        return this.#active === null;
    }

    activeOperation(): Operation | null {
        return this.#active;
    }

    acquire(operation: Operation): (() => void) | null {
        if (this.#active !== null) {
            return null;
        }
        this.#active = operation;
        this.#emit();
        let released = false;
        return (): void => {
            if (released) {
                return;
            }
            released = true;
            if (this.#active !== operation) {
                throw new Error(`${this.#diagnosticsModule} operation gate lease ownership changed.`);
            }
            this.#active = null;
            this.#emit();
        };
    }

    subscribe(listener: () => void): () => void {
        this.#listeners.add(listener);
        return (): void => {
            this.#listeners.delete(listener);
        };
    }

    #emit(): void {
        for (const listener of this.#listeners) {
            try {
                listener();
            } catch (error) {
                errorHandler.warn(this.#diagnosticsModule, 'Operation-state subscriber failed', ensureError(error));
            }
        }
    }
}

export { OperationGate };
