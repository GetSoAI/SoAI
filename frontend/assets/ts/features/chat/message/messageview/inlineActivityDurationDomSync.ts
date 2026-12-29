/* SoAI - Chat feature inline activity duration DOM sync [frontend/assets/ts/features/chat/message/messageview/inlineActivityDurationDomSync.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readWaitActivity, resolveWaitRowTiming } from '@features/chat/toolactivity/waitPresentation.ts';
import { syncTextContent } from '@core/dom/patching.ts';
import { isEpochMsNumber } from '@core/time/epochMs.ts';
import { INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE, resolveInlineActivityDurationLabel, type InlineActivityDurationArguments } from '@features/chat/message/messageview/inlineActivityDuration.ts';
import { syncInlineActivityDurationReserveStyle } from '@features/chat/message/messageview/inlineActivityDurationReserveStyle.ts';
import { insertBeforeHeaderActions, isHeaderOwnedDurationNode, resolveHeaderChildren, resolveInlineActivityHeader } from '@features/chat/message/messageview/inlineActivityHeaderChildrenDomOps.ts';

type InlineActivityDomCacheEntry = {
    header: HTMLElement;
    durationNode: HTMLElement | null;
    actionButton: HTMLElement | null;
};

type InlineActivityDurationSyncResult = {
    hasDuration: boolean;
    updated: boolean;
    nextWaitDelayMs?: number | null;
};

const inlineActivityDomCache = new WeakMap<HTMLElement, InlineActivityDomCacheEntry>();

const resolveStartedAtMs = (activity: Element): number | null => {
    const raw = activity.getAttribute('data-started-at-ms');
    if (!raw) {
        return null;
    }
    const startedAtMs = Number(raw);
    if (!Number.isFinite(startedAtMs) || !Number.isInteger(startedAtMs) || !isEpochMsNumber(startedAtMs)) {
        return null;
    }
    return startedAtMs;
};

const resolveOrCreateDurationNode = (header: HTMLElement): HTMLElement => {
    const children = resolveHeaderChildren(header);
    const existing = children.duration;
    if (existing instanceof HTMLElement) {
        const actionButton = children.stopButton ?? children.closeButton;
        if (actionButton instanceof HTMLElement && existing.nextSibling !== actionButton) {
            header.insertBefore(existing, actionButton);
        }
        return existing;
    }
    const created = header.ownerDocument.createElement('span');
    created.className = 'inline-activity-duration';
    insertBeforeHeaderActions(header, created);
    return created;
};

const resolveInlineActivityDomCacheEntry = (activity: HTMLElement): InlineActivityDomCacheEntry | null => {
    const cached = inlineActivityDomCache.get(activity) ?? null;
    const cachedHeader = cached?.header;
    const header = cachedHeader && cachedHeader.isConnected && activity.contains(cachedHeader) ? cachedHeader : resolveInlineActivityHeader(activity);
    if (header === null) {
        inlineActivityDomCache.delete(activity);
        return null;
    }
    const headerChildren = resolveHeaderChildren(header);
    const actionButton = headerChildren.stopButton ?? headerChildren.closeButton;
    const cachedDurationNode = cached?.durationNode;
    const durationNode = cachedDurationNode && cachedDurationNode.isConnected && header.contains(cachedDurationNode) && isHeaderOwnedDurationNode(header, cachedDurationNode) ? cachedDurationNode : headerChildren.duration;
    const nextEntry = {
        header,
        durationNode,
        actionButton
    };
    inlineActivityDomCache.set(activity, nextEntry);
    return nextEntry;
};

const syncInlineActivityDurationForArguments = (activity: HTMLElement, cacheEntry: InlineActivityDomCacheEntry, durationArguments: InlineActivityDurationArguments): InlineActivityDurationSyncResult => {
    const wait = durationArguments.status === 'running' && durationArguments.nowMs !== undefined ? readWaitActivity(activity) : null;
    const timing = wait === null || durationArguments.nowMs === undefined ? null : resolveWaitRowTiming(wait, durationArguments.nowMs);
    const nextLabel = timing === null ? resolveInlineActivityDurationLabel(durationArguments) : timing.text;
    if (nextLabel === null) {
        return timing === null ? { hasDuration: false, updated: false } : { hasDuration: false, updated: removeInlineActivityDuration(activity), nextWaitDelayMs: null };
    }
    const header = cacheEntry.header;
    const durationNode = cacheEntry.durationNode && cacheEntry.durationNode.isConnected ? cacheEntry.durationNode : resolveOrCreateDurationNode(header);
    cacheEntry.durationNode = durationNode;
    if (durationNode.hasAttribute(INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE)) {
        if (durationArguments.status === 'running') return { hasDuration: true, updated: false };
        durationNode.removeAttribute(INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE);
    }
    let updated = false;
    if (cacheEntry.actionButton && cacheEntry.actionButton.isConnected && durationNode.nextSibling !== cacheEntry.actionButton) {
        header.insertBefore(durationNode, cacheEntry.actionButton);
        updated = true;
    }
    if (syncInlineActivityDurationReserveStyle(durationNode, durationArguments)) {
        updated = true;
    }
    updated = syncTextContent(durationNode, nextLabel) || updated;
    return timing === null ? { hasDuration: true, updated } : { hasDuration: true, updated, nextWaitDelayMs: timing.delay };
};

const syncRunningInlineActivityDuration = (activity: HTMLElement, nowMs: number): InlineActivityDurationSyncResult => {
    const startedAtMs = resolveStartedAtMs(activity);
    const cacheEntry = resolveInlineActivityDomCacheEntry(activity);
    if (startedAtMs === null || cacheEntry === null) return { hasDuration: false, updated: false };
    return syncInlineActivityDurationForArguments(activity, cacheEntry, { status: 'running', startedAtMs, nowMs });
};

const syncSettledInlineActivityDuration = (activity: HTMLElement, durationMs: number, animateEntrance = false): InlineActivityDurationSyncResult => {
    const cacheEntry = resolveInlineActivityDomCacheEntry(activity);
    if (cacheEntry === null) {
        return { hasDuration: false, updated: false };
    }
    const hadDuration = cacheEntry.durationNode !== null && cacheEntry.durationNode.isConnected;
    const result = syncInlineActivityDurationForArguments(activity, cacheEntry, {
        status: 'completed',
        durationMs
    });
    if (animateEntrance && !hadDuration && cacheEntry.durationNode !== null) {
        cacheEntry.durationNode.classList.add('inline-activity-duration--enter');
    }
    return result;
};

const removeInlineActivityDuration = (activity: HTMLElement): boolean => {
    const cacheEntry = resolveInlineActivityDomCacheEntry(activity);
    if (cacheEntry === null) {
        return false;
    }
    const durationNode = cacheEntry.durationNode;
    if (!(durationNode instanceof HTMLElement) || !durationNode.isConnected) {
        return false;
    }
    durationNode.remove();
    cacheEntry.durationNode = null;
    return true;
};

export { removeInlineActivityDuration, resolveStartedAtMs, syncRunningInlineActivityDuration, syncSettledInlineActivityDuration };
export type { InlineActivityDurationSyncResult };
