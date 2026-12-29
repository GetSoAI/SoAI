/* SoAI - Chat feature apply patch header preview [frontend/assets/ts/features/chat/message/messageview/applyPatchHeaderPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isString } from '@core/typeGuards.ts';
import { distinguishFileHeaderName } from '@features/chat/toolactivity/fileHeaderPreview.ts';
import { resolvePayloadRecord } from '@features/chat/toolactivity/payloadReaders.ts';
import type { InlineToolActivitySegment } from '@features/chat/message/messageview/types.ts';

type PatchPreviewOperation = {
    type: 'add' | 'delete' | 'update';
    path: string;
    destinationPath: string | null;
};

const resolvePatchPreviewOperation = (line: string): PatchPreviewOperation | null => {
    if (line.startsWith('*** Add File: ')) {
        return { type: 'add', path: line.slice('*** Add File: '.length).trim(), destinationPath: null };
    }
    if (line.startsWith('*** Delete File: ')) {
        return { type: 'delete', path: line.slice('*** Delete File: '.length).trim(), destinationPath: null };
    }
    if (line.startsWith('*** Update File: ')) {
        return { type: 'update', path: line.slice('*** Update File: '.length).trim(), destinationPath: null };
    }
    return null;
};

const resolveApplyPatchHeaderPreview = (segment: InlineToolActivitySegment): string => {
    const argumentsRecord = resolvePayloadRecord(segment.inputArguments);
    const input = argumentsRecord?.['input'];
    if (!isString(input)) {
        return '';
    }
    const operations: PatchPreviewOperation[] = [];
    for (const line of input.split('\n')) {
        if (line.trim() === '*** End Patch') break;
        const operation = resolvePatchPreviewOperation(line);
        if (operation !== null && operation.path.length > 0) operations.push(operation);
        const previous = operations[operations.length - 1];
        if (previous?.type === 'update' && line.startsWith('*** Move to: ')) {
            previous.destinationPath = line.slice('*** Move to: '.length).trim() || null;
        }
    }
    const first = operations[0] ?? null;
    if (first === null) {
        return '';
    }
    const suffix = operations.length > 1 ? ` +${String(operations.length - 1)}` : '';
    const paths = operations.flatMap((operation) => (operation.destinationPath ? [operation.path, operation.destinationPath] : [operation.path]));
    const destination = first.destinationPath ? ` → ${distinguishFileHeaderName(first.destinationPath, paths)}` : '';
    const labels = { add: 'Add file', delete: 'Delete file', update: 'Update file' };
    return `${labels[first.type]}: ${distinguishFileHeaderName(first.path, paths)}${destination}${suffix}`;
};

export { resolveApplyPatchHeaderPreview };
