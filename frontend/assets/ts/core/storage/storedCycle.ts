/* SoAI - Persist cyclic display selections [frontend/assets/ts/core/storage/storedCycle.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

interface SelectionStorage {
    get: (key: string) => JsonValue | undefined;
    set: (key: string, value: string) => void;
}

type Choice = string | { key: string };

const choiceKey = (choice: Choice): string => (typeof choice === 'string' ? choice : choice.key);

class StoredCycle<Selection extends Choice> {
    #current: Selection;

    constructor(
        private readonly storage: SelectionStorage | undefined,
        private readonly key: string,
        private readonly choices: readonly Selection[]
    ) {
        const first = choices[0];
        if (first === undefined) throw new Error('Display selection requires at least one choice');
        this.#current = first;
        if (!storage) return;
        try {
            const saved = storage.get(key);
            this.#current = choices.find((choice) => choiceKey(choice) === saved) ?? first;
        } catch (error) {
            errorHandler.warn('StoredCycle', 'Failed to read display selection', ensureError(error));
        }
    }

    get current(): Selection {
        return this.#current;
    }

    get next(): Selection {
        const index = (this.choices.indexOf(this.#current) + 1) % this.choices.length;
        const next = this.choices[index];
        if (next === undefined) throw new Error('Invalid display selection index');
        return next;
    }

    advance(): Selection {
        this.#current = this.next;
        try {
            this.storage?.set(this.key, choiceKey(this.current));
        } catch (error) {
            errorHandler.warn('StoredCycle', 'Failed to persist display selection', ensureError(error));
        }
        return this.current;
    }
}

export { StoredCycle };
export type { SelectionStorage };
