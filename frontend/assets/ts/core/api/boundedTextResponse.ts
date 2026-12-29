/* SoAI - Bounded UTF-8 previews from HTTP response streams [frontend/assets/ts/core/api/boundedTextResponse.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';

interface BoundedResponseText {
    content: string;
    truncated: boolean;
}

const readBoundedResponseText = async (response: Response, maximumBytes: number, signal: AbortSignal): Promise<BoundedResponseText> => {
    if (!Number.isSafeInteger(maximumBytes) || maximumBytes <= 0) throw new RangeError('Text response byte limit must be positive.');
    const reader = response.body?.getReader();
    if (reader === undefined) return { content: '', truncated: false };
    const decoder = new TextDecoder();
    const parts: string[] = [];
    let remaining = maximumBytes;
    let bodyComplete = false;
    try {
        while (true) {
            throwIfAborted(signal);
            const part = await raceWithAbortSignal(reader.read(), signal);
            if (part.done) {
                bodyComplete = true;
                parts.push(decoder.decode());
                return { content: parts.join(''), truncated: false };
            }
            const consumed = Math.min(remaining, part.value.byteLength);
            if (consumed > 0) parts.push(decoder.decode(part.value.subarray(0, consumed), { stream: true }));
            remaining -= consumed;
            if (consumed < part.value.byteLength) return { content: parts.join(''), truncated: true };
        }
    } finally {
        try {
            if (!bodyComplete) await reader.cancel().catch((error) => errorHandler.debug('Preview', 'Text preview reader cancellation failed', ensureError(error)));
        } finally {
            reader.releaseLock();
        }
    }
};

export { readBoundedResponseText };
export type { BoundedResponseText };
