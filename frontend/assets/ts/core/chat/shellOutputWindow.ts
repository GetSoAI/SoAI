/* SoAI - Bounded shell output range reconciliation [frontend/assets/ts/core/chat/shellOutputWindow.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ShellOutputRange, ShellOutputWindow } from '@core/api/contracts/shellOutputContracts.ts';
import { sliceTextLines, sliceUnicodeCodePoints, unicodeCodePointLength } from '@core/primitives/text.ts';

const boundShellOutputRange = (range: ShellOutputRange, maxChars: number, maxLines: number, edge: 'head' | 'tail' = 'tail'): ShellOutputRange => {
    const length = range.endChars - range.startChars;
    let output = edge === 'tail' ? sliceUnicodeCodePoints(range.output, Math.max(0, length - maxChars)) : sliceUnicodeCodePoints(range.output, 0, maxChars);
    if (edge === 'tail') {
        output = sliceTextLines(output, maxLines, edge);
        return { ...range, output, startChars: range.endChars - unicodeCodePointLength(output) };
    }
    output = sliceTextLines(output, maxLines, edge);
    return { ...range, output, endChars: range.startChars + unicodeCodePointLength(output) };
};

const mergeShellOutputRanges = (existing: ShellOutputRange | null | undefined, incoming: ShellOutputRange | null | undefined, maxChars: number): ShellOutputRange | null => {
    if (incoming == null) return existing ?? null;
    if (existing == null) return incoming;
    if (existing.sessionId !== incoming.sessionId) return null;
    if (incoming.startChars > existing.endChars || incoming.endChars < existing.startChars) return null;
    const overlapStart = Math.max(existing.startChars, incoming.startChars);
    const overlapEnd = Math.min(existing.endChars, incoming.endChars);
    if (overlapStart < overlapEnd && sliceUnicodeCodePoints(existing.output, overlapStart - existing.startChars, overlapEnd - existing.startChars) !== sliceUnicodeCodePoints(incoming.output, overlapStart - incoming.startChars, overlapEnd - incoming.startChars)) throw new Error('Shell output ranges contain conflicting text.');
    const earlier = existing.startChars <= incoming.startChars ? existing : incoming;
    const later = earlier === existing ? incoming : existing;
    const output = earlier.output + sliceUnicodeCodePoints(later.output, Math.max(0, earlier.endChars - later.startChars));
    const endChars = Math.max(existing.endChars, incoming.endChars);
    const startChars = Math.min(existing.startChars, incoming.startChars);
    return boundShellOutputRange({ sessionId: existing.sessionId, output, startChars, endChars }, maxChars, Number.MAX_SAFE_INTEGER);
};

const mergeShellOutputWindows = (existing: ShellOutputWindow | null, incoming: ShellOutputWindow, edge: 'head' | 'tail' = 'tail'): ShellOutputWindow => {
    if (existing !== null && incoming.sourceId === existing.sourceId && incoming.revision < existing.revision) return existing;
    if (existing === null || incoming.reset || existing.sourceId !== incoming.sourceId) return incoming;
    const merged = mergeShellOutputRanges(existing, incoming, incoming.maxChars * 2);
    if (merged === null) return incoming;
    const startChars = Math.max(merged.startChars, incoming.retainedStartChars);
    const endChars = Math.min(merged.endChars, incoming.retainedEndChars);
    const retained = { ...merged, startChars, endChars, output: sliceUnicodeCodePoints(merged.output, startChars - merged.startChars, endChars - merged.startChars) };
    const bounded = boundShellOutputRange(retained, incoming.maxChars, incoming.maxLines, edge);
    return { ...incoming, ...bounded, hasOlder: bounded.startChars > incoming.retainedStartChars, hasNewer: bounded.endChars < incoming.retainedEndChars };
};

export { boundShellOutputRange, mergeShellOutputRanges, mergeShellOutputWindows };
