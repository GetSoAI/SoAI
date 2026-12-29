/* SoAI - Stable text selection across DOM presentation changes [frontend/assets/ts/core/dom/textSelection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { collectTextNodes, resolveTextNodeOffset } from '@core/dom/textNodes.ts';

type TextSelectionPoint = { node: Node; offset: number; textOffset: number | null };
type TextSelectionSnapshot = { selection: Selection; anchor: TextSelectionPoint; focus: TextSelectionPoint; prefix: string };

type ExpandedSelectionState = { expanded: boolean | null };

const expandedSelectionStates = new WeakMap<Document, ExpandedSelectionState>();

const readExpandedSelection = (documentRef: Document): boolean => {
    const selection = documentRef.getSelection();
    return selection !== null && !selection.isCollapsed;
};

const hasExpandedTextSelection = (documentRef: Document): boolean => {
    let state = expandedSelectionStates.get(documentRef);
    if (state === undefined) {
        const trackedState: ExpandedSelectionState = { expanded: null };
        documentRef.addEventListener('selectstart', () => {
            trackedState.expanded = true;
        });
        documentRef.addEventListener('selectionchange', () => {
            trackedState.expanded = null;
        });
        expandedSelectionStates.set(documentRef, trackedState);
        state = trackedState;
    }
    state.expanded ??= readExpandedSelection(documentRef);
    return state.expanded;
};

const captureTextSelection = (root: HTMLElement, affectedRoot: Node = root): TextSelectionSnapshot | null => {
    if (!root.isConnected || !hasExpandedTextSelection(root.ownerDocument)) return null;
    const selection = root.ownerDocument.getSelection();
    if (selection === null || selection.isCollapsed || selection.rangeCount !== 1 || selection.anchorNode === null || selection.focusNode === null || (!affectedRoot.contains(selection.anchorNode) && !affectedRoot.contains(selection.focusNode)) || selection.toString().length === 0) return null;
    const capturePoint = (node: Node, offset: number): TextSelectionPoint => {
        if (!root.contains(node)) return { node, offset, textOffset: null };
        const range = root.ownerDocument.createRange();
        range.selectNodeContents(root);
        range.setEnd(node, offset);
        return { node, offset, textOffset: range.toString().length };
    };
    const anchor = capturePoint(selection.anchorNode, selection.anchorOffset);
    const focus = capturePoint(selection.focusNode, selection.focusOffset);
    const end = Math.max(anchor.textOffset ?? 0, focus.textOffset ?? 0);
    return { selection, anchor, focus, prefix: (root.textContent ?? '').slice(0, end) };
};

const restoreTextSelection = (root: HTMLElement, snapshot: TextSelectionSnapshot | null): void => {
    if (snapshot === null || !root.isConnected || !(root.textContent ?? '').startsWith(snapshot.prefix)) return;
    const nodes = collectTextNodes(root);
    const resolvePoint = (point: TextSelectionPoint): { node: Node; offset: number } | null => {
        if (point.textOffset === null) return point.node.isConnected ? point : null;
        return resolveTextNodeOffset(nodes, point.textOffset);
    };
    const anchor = resolvePoint(snapshot.anchor);
    const focus = resolvePoint(snapshot.focus);
    if (anchor === null || focus === null) return;
    if (snapshot.selection.anchorNode === anchor.node && snapshot.selection.anchorOffset === anchor.offset && snapshot.selection.focusNode === focus.node && snapshot.selection.focusOffset === focus.offset) return;
    snapshot.selection.setBaseAndExtent(anchor.node, anchor.offset, focus.node, focus.offset);
};

export { captureTextSelection, restoreTextSelection };
