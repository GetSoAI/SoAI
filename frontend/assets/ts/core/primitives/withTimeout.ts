/* SoAI - Promise timeout primitive [frontend/assets/ts/core/primitives/withTimeout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

type WithTimeoutOptions = {
    timeoutMs: number;
    timeoutMessage: string;
};

const raceWithDeadline = async <T>(operation: () => Promise<T>, options: WithTimeoutOptions, context: string, onTimeout?: () => void): Promise<T> => {
    const timeoutMs = options.timeoutMs;
    if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
        throw new Error(`${context} requires a positive finite timeoutMs value`);
    }
    const timeoutMessage = options.timeoutMessage.trim();
    if (!timeoutMessage) {
        throw new Error(`${context} requires a non-empty timeoutMessage`);
    }

    let timeoutId: ReturnType<typeof setTimeout> | null = null;
    const timeoutPromise = new Promise<never>((_unusedValue, reject) => {
        timeoutId = setTimeout(() => {
            reject(new Error(timeoutMessage));
            onTimeout?.();
        }, timeoutMs);
    });

    try {
        return await Promise.race([operation(), timeoutPromise]);
    } finally {
        if (timeoutId !== null) {
            clearTimeout(timeoutId);
        }
    }
};

const withTimeout = <T>(promise: Promise<T>, options: WithTimeoutOptions): Promise<T> => raceWithDeadline(() => promise, options, 'withTimeout');

export { raceWithDeadline, withTimeout };
export type { WithTimeoutOptions };
