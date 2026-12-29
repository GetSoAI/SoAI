/* SoAI - Stable shell output scroll anchors [frontend/assets/ts/features/chat/toolactivity/shellOutputScroll.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ShellOutputWindow } from '@core/api/contracts/shellOutputContracts.ts';
import { terminalDisplayPrefixLength } from '@core/ansi/sgrSegments.ts';
import { collectTextNodes, resolveTextNodeOffset } from '@core/dom/textNodes.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { sliceUnicodeCodePoints } from '@core/primitives/text.ts';

interface ShellOutputScrollAnchor {
    character: number;
    top: number;
}

const measureOutputCharacter = (pre: HTMLElement, textOffset: number): number | null => {
    const point = resolveTextNodeOffset(collectTextNodes(pre), textOffset);
    if (point === null || point.node.length === 0) return null;
    const range = pre.ownerDocument.createRange();
    let start = Math.min(point.offset, point.node.length - 1);
    if (start > 0 && (point.node.data.codePointAt(start - 1) ?? 0) > 0xffff) start -= 1;
    range.setStart(point.node, start);
    range.setEnd(point.node, start + ((point.node.data.codePointAt(start) ?? 0) > 0xffff ? 2 : 1));
    return measureLayoutBox(range).top - measureLayoutBox(pre).top;
};

const captureShellOutputScrollAnchor = (pre: HTMLElement, window: ShellOutputWindow): ShellOutputScrollAnchor | null => {
    const first = pre.scrollTop <= 2;
    const character = first ? window.startChars : Math.max(window.startChars, window.endChars - 1);
    const prefix = sliceUnicodeCodePoints(window.output, 0, character - window.startChars);
    const offset = terminalDisplayPrefixLength(window.output, prefix.length);
    const top = measureOutputCharacter(pre, offset);
    return top === null ? null : { character, top };
};

const restoreShellOutputScrollAnchor = (pre: HTMLElement, window: ShellOutputWindow, anchor: ShellOutputScrollAnchor | null): void => {
    if (anchor === null || anchor.character < window.startChars || anchor.character >= window.endChars) return;
    const offset = terminalDisplayPrefixLength(window.output, sliceUnicodeCodePoints(window.output, 0, anchor.character - window.startChars).length);
    const top = measureOutputCharacter(pre, offset);
    if (top !== null) pre.scrollTop += top - anchor.top;
};

export { captureShellOutputScrollAnchor, restoreShellOutputScrollAnchor };
export type { ShellOutputScrollAnchor };
