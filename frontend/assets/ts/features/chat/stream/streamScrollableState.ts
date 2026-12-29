/* SoAI - Chat feature stream scrollable state [frontend/assets/ts/features/chat/stream/streamScrollableState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readScrollInlineStart, scrollToInlineStart } from '@core/layout/direction.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { isString } from '@core/typeGuards.ts';
import { collectMatchingElements } from '@features/chat/stream/streamDomQueries.ts';

type KeyedScrollState = {
    scrollTop: number;
    scrollInlineStart: number;
    stickToBottom: boolean;
    stickToInlineEnd: boolean;
};

const SCROLL_EDGE_TOLERANCE_PX = 2;
const ASSISTANT_CODE_VIEWPORT = '.assistant.chat-message:not(.chat-message--compaction-boundary) > .message-content > .message-text .message-code-block > pre > code:not(.inline-activity-details *)';

type ScrollableType = 'pre' | 'details' | 'assistant-code';
type ScrollableScope = 'all' | 'assistant-previews';
type ScrollRestoreOptions = { scope?: ScrollableScope; followNewPreviews?: boolean };

const resolveCustomScrollKey = (node: HTMLElement): string | null => {
    const raw = node.getAttribute('data-scroll-key');
    if (!isString(raw) || !raw.trim()) {
        return null;
    }
    return raw.trim();
};

const resolveScrollableGroupKey = (node: HTMLElement): string => {
    const activity = node.closest('.inline-activity[data-call-id]');
    const callIdValue = activity?.getAttribute('data-call-id') ?? '';
    const callId = toTrimmedString(callIdValue);
    return callId ? `call:${callId}` : 'message';
};

const resolveScrollableType = (node: HTMLElement, scope: ScrollableScope = 'all'): ScrollableType | null => {
    if (node.localName === 'code' && node.matches(ASSISTANT_CODE_VIEWPORT)) {
        return 'assistant-code';
    }
    if (scope === 'assistant-previews') return null;
    if (node.localName === 'pre') {
        return 'pre';
    }
    if (node.classList.contains('inline-activity-details')) {
        return 'details';
    }
    return null;
};

const resolveScrollableStateKey = (node: HTMLElement, scrollableType: ScrollableType, orderByGroupAndType: Map<string, number>): string => {
    const customKey = resolveCustomScrollKey(node);
    if (customKey) {
        return `custom:${customKey}`;
    }
    const groupKey = resolveScrollableGroupKey(node);
    const orderKey = `${groupKey}:${scrollableType}`;
    const ordinal = (orderByGroupAndType.get(orderKey) ?? 0) + 1;
    orderByGroupAndType.set(orderKey, ordinal);
    return `${groupKey}:${scrollableType}:${String(ordinal)}`;
};

const collectScrollableNodes = (container: Element, scope: ScrollableScope = 'all'): HTMLElement[] => collectMatchingElements(container, scope === 'assistant-previews' ? 'pre > code' : 'pre > code, pre, .inline-activity-details');

const resolveScrollableStateKeyForTarget = (container: Element, target: HTMLElement): string | null => {
    const orderByGroupAndType = new Map<string, number>();
    for (const node of collectScrollableNodes(container)) {
        const scrollableType = resolveScrollableType(node);
        if (!scrollableType) {
            continue;
        }
        const key = resolveScrollableStateKey(node, scrollableType, orderByGroupAndType);
        if (node === target) {
            return key;
        }
    }
    return null;
};

const scrollNodeToBottom = (node: HTMLElement): void => {
    const bottom = Math.max(0, node.scrollHeight - node.clientHeight);
    if (node.scrollTop !== bottom) node.scrollTop = bottom;
};

export const readKeyedScrollableState = (container: Element, scope: ScrollableScope = 'all'): Map<string, KeyedScrollState> | null => {
    const nodes = collectScrollableNodes(container, scope);
    if (nodes.length === 0) {
        return null;
    }
    const orderByGroupAndType = new Map<string, number>();
    const state = new Map<string, KeyedScrollState>();
    for (const node of nodes) {
        const scrollableType = resolveScrollableType(node, scope);
        if (!scrollableType) {
            continue;
        }
        const key = resolveScrollableStateKey(node, scrollableType, orderByGroupAndType);
        const maxTop = node.scrollHeight - node.clientHeight;
        const maxLeft = node.scrollWidth - node.clientWidth;
        if (scrollableType !== 'details' && maxTop <= 0 && maxLeft <= 0) {
            continue;
        }
        const scrollTop = node.scrollTop;
        const scrollInlineStart = maxLeft > 0 ? readScrollInlineStart(node) : 0;
        state.set(key, {
            scrollTop,
            scrollInlineStart,
            stickToBottom: maxTop - scrollTop <= SCROLL_EDGE_TOLERANCE_PX,
            stickToInlineEnd: maxLeft - scrollInlineStart <= SCROLL_EDGE_TOLERANCE_PX
        });
    }
    return state.size > 0 ? state : null;
};

export const applyKeyedScrollableState = (container: Element | Element[], state: Map<string, KeyedScrollState> | null, options: ScrollRestoreOptions = {}): Set<string> => {
    const appliedKeys = new Set<string>();
    if (!state?.size && !options.followNewPreviews) {
        return appliedKeys;
    }
    const nodes = Array.isArray(container) ? container.flatMap((root) => collectScrollableNodes(root, options.scope)) : collectScrollableNodes(container, options.scope);
    const orderByGroupAndType = new Map<string, number>();
    for (const node of nodes) {
        const scrollableType = resolveScrollableType(node, options.scope);
        if (!scrollableType) {
            continue;
        }
        const key = resolveScrollableStateKey(node, scrollableType, orderByGroupAndType);
        const stored = state?.get(key);
        if (!stored) {
            if (options.followNewPreviews && scrollableType === 'assistant-code') scrollNodeToBottom(node);
            continue;
        }
        appliedKeys.add(key);
        if (stored.stickToBottom) {
            scrollNodeToBottom(node);
        } else {
            const maxTop = Math.max(0, node.scrollHeight - node.clientHeight);
            const top = clampNumber(stored.scrollTop, 0, maxTop);
            if (node.scrollTop !== top) node.scrollTop = top;
        }
        const maxLeft = Math.max(0, node.scrollWidth - node.clientWidth);
        if (maxLeft > 0) {
            const left = stored.stickToInlineEnd ? maxLeft : clampNumber(stored.scrollInlineStart, 0, maxLeft);
            if (readScrollInlineStart(node) !== left) scrollToInlineStart(node, left, 'instant');
        }
    }
    return appliedKeys;
};

export const applyKeyedScrollableStateWithBottomDefault = (container: Element, state: Map<string, KeyedScrollState> | null, bottomDefaultNode: HTMLElement): void => {
    const targetKey = resolveScrollableStateKeyForTarget(container, bottomDefaultNode);
    const appliedKeys = state ? applyKeyedScrollableState(container, state) : new Set<string>();
    if (targetKey === null || !appliedKeys.has(targetKey)) {
        scrollNodeToBottom(bottomDefaultNode);
    }
};
