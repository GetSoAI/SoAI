/* SoAI - Shared primitives with abortable timeout [frontend/assets/ts/core/primitives/withAbortableTimeout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { raceWithDeadline, type WithTimeoutOptions } from '@core/primitives/withTimeout.ts';

const withAbortableTimeout = <T>(operation: (signal: AbortSignal) => Promise<T>, options: WithTimeoutOptions): Promise<T> => {
    const controller = new AbortController();
    return raceWithDeadline(
        () => operation(controller.signal),
        options,
        'withAbortableTimeout',
        () => controller.abort()
    );
};

export { withAbortableTimeout };
