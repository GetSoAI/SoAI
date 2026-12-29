/* SoAI - Advanced scroll preview minimap synchronization [frontend/assets/ts/features/chat/chatuimanager/advancedScrollPreviewDomMinimap.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampNumber } from '@core/primitives/clampNumber.ts';
import { collectSourceEntries, invalidateMinimapContent, type StreamingBlocks, measureMinimapContent, cloneMinimapMessage, type MinimapCloneLayout, mutationTouchesMessageList, patchMinimapCloneInPlace, resolveMinimapCloneStateSignature } from '@features/chat/chatuimanager/advancedScrollPreviewDomClones.ts';
import type { LayoutMetrics } from '@features/chat/chatuimanager/advancedScrollPreviewLayout.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';
import type { MainTimelineCoordinator } from '@features/chat/mainTimelineCoordinator.ts';

export type AdvancedScrollPreviewDomMinimapRuntime = {
    markDirtyFromMutations: (mutations: MutationRecord[]) => boolean;
    markDirtyFromResize: (entries: readonly ResizeObserverEntry[]) => void;
    measure: (layout: LayoutMetrics) => AdvancedScrollPreviewDomMinimapMeasurement | null;
    apply: (measurement: AdvancedScrollPreviewDomMinimapMeasurement) => boolean;
    hasVisibleContent: () => boolean;
    dispose: () => void;
};

type MinimapMeasuredEntry = {
    messageId: string;
    source: HTMLElement;
    layout: MinimapCloneLayout;
};

type AdvancedScrollPreviewDomMinimapMeasurement = {
    entries: readonly MinimapMeasuredEntry[];
    paints: Map<string, (marker: HTMLElement) => void>;
    orderedIds: readonly string[] | null;
};

const isMessageId = (value: string | null): value is string => typeof value === 'string' && value.trim().length > 0;

const projectAdvancedScrollPosition = (topPx: number, scrollHeight: number, overlayHeight: number): number => (scrollHeight > 0 ? clampNumber(topPx / scrollHeight, 0, 1) * Math.max(0, overlayHeight) : 0);

export const createAdvancedScrollPreviewDomMinimapRuntime = (input: { runtime: ChatUIManagerContext['dependencies']['runtime']; requestContent: () => void; coordinator: MainTimelineCoordinator; doc: Document; messagesArea: HTMLElement; messagesRoot: HTMLElement; overlay: HTMLElement; host: HTMLElement }): AdvancedScrollPreviewDomMinimapRuntime => {
    const { runtime, requestContent, coordinator, doc, messagesArea, messagesRoot, overlay, host } = input;

    const observedSourceById = new Map<string, HTMLElement>();
    let observedMessageIdBySource = new WeakMap<HTMLElement, string>();
    const resizeDisposerById = new Map<string, () => void>();
    let needsFullReconcile = true;
    let earliestDirtyIndex: number | null = null;
    let isDisposed = false;
    let orderedSources: HTMLElement[] = [];
    let sourceIndexByElement = new WeakMap<HTMLElement, number>();
    let cloneOrderDirty = true;
    let lastProjection: { hasUsableWidth: boolean; heightPx: number; scrollHeight: number } | null = null;
    const sourceGeometryById = new Map<string, { topPx: number; heightPx: number }>();

    const cloneById = new Map<string, HTMLElement>();
    const cloneStateSignatureById = new Map<string, string>();

    let streams = new WeakMap<HTMLElement, StreamingBlocks>();
    const dirty = new Set<HTMLElement>();
    let timer: number | null = null;
    const invalidate = (source: HTMLElement): void => {
        const pending = dirty.size > 0;
        dirty.add(source);
        if (pending || timer !== null) return;
        timer = runtime.setTimer(() => {
            timer = null;
            requestContent();
        }, 180);
    };
    const refreshAll = (): void => {
        streams = new WeakMap();
        for (const source of orderedSources) invalidate(source);
    };
    const clearTheme = runtime.on(doc.defaultView ?? doc, 'themeChanged', refreshAll);
    const clearLoad = runtime.on(
        messagesRoot,
        'load',
        (event) => {
            if (event.target instanceof HTMLImageElement) markContent(event.target);
        },
        { capture: true }
    );

    const root = doc.createElement('div');
    root.className = 'chat-advanced-scroll-minimap-root';
    const inner = doc.createElement('div');
    inner.className = 'chat-advanced-scroll-minimap-inner';
    const minimapArea = doc.createElement('div');
    minimapArea.className = 'chat-advanced-scroll-minimap-area';
    const minimapMessages = doc.createElement('div');
    minimapMessages.className = 'chat-advanced-scroll-minimap-messages';
    minimapArea.appendChild(minimapMessages);
    inner.appendChild(minimapArea);
    root.appendChild(inner);

    host.replaceChildren(root);

    const observeSourceMessage = (messageId: string, source: HTMLElement): void => {
        const existing = observedSourceById.get(messageId) ?? null;
        if (existing === source) {
            return;
        }
        if (existing) {
            dirty.delete(existing);
            resizeDisposerById.get(messageId)?.();
        }
        streams.delete(source);
        dirty.add(source);
        observedSourceById.set(messageId, source);
        observedMessageIdBySource.set(source, messageId);
        resizeDisposerById.set(messageId, coordinator.observeResize(source));
    };

    const reconcileSources = (): void => {
        const reconciledSources = collectSourceEntries(messagesRoot);
        cloneOrderDirty = cloneOrderDirty || reconciledSources.length !== orderedSources.length || reconciledSources.some((source, index) => source !== orderedSources[index]);
        orderedSources = reconciledSources;
        sourceIndexByElement = new WeakMap();
        for (let index = 0; index < orderedSources.length; index += 1) {
            const source = orderedSources[index];
            if (source) sourceIndexByElement.set(source, index);
        }
        earliestDirtyIndex = 0;
        needsFullReconcile = false;
    };

    const refreshDirtyGeometry = (): number | null => {
        const dirtyIndex = earliestDirtyIndex;
        if (dirtyIndex === null) return null;
        for (let index = dirtyIndex; index < orderedSources.length; index += 1) {
            const source = orderedSources[index];
            if (!source) continue;
            const rawMessageId = source.getAttribute('data-id');
            if (!isMessageId(rawMessageId)) continue;
            const messageId = rawMessageId.trim();
            observeSourceMessage(messageId, source);
            sourceGeometryById.set(messageId, { topPx: source.offsetTop, heightPx: coordinator.getCachedElementHeight(source) ?? source.offsetHeight });
        }
        earliestDirtyIndex = null;
        return dirtyIndex;
    };

    const measure = (layout: LayoutMetrics): AdvancedScrollPreviewDomMinimapMeasurement | null => {
        if (isDisposed || !host.isConnected || !messagesArea.isConnected || !messagesRoot.isConnected || !overlay.isConnected) {
            return null;
        }
        const { grooveHeight: heightPx, scrollHeight } = layout;
        const hasUsableWidth = overlay.clientWidth > 0;
        if (needsFullReconcile) reconcileSources();
        const projectionViewportChanged = lastProjection === null || lastProjection.heightPx !== heightPx || lastProjection.hasUsableWidth !== hasUsableWidth;
        const scrollHeightChanged = lastProjection === null || lastProjection.scrollHeight !== scrollHeight;
        const projectionChanged = projectionViewportChanged || scrollHeightChanged;
        if (cloneOrderDirty || projectionViewportChanged || (scrollHeightChanged && earliestDirtyIndex === null)) earliestDirtyIndex = 0;
        const geometryDirtyIndex = refreshDirtyGeometry();
        const projectionDirtyIndex = projectionChanged ? 0 : geometryDirtyIndex;
        lastProjection = { hasUsableWidth, heightPx, scrollHeight };
        const paints = new Map<string, (marker: HTMLElement) => void>();
        if (timer === null) {
            for (const source of dirty) {
                dirty.delete(source);
                const messageId = observedMessageIdBySource.get(source);
                if (!messageId || source.parentElement !== messagesRoot || observedSourceById.get(messageId) !== source) continue;
                paints.set(messageId, measureMinimapContent(source, streams));
                if (paints.size >= 8) break;
            }
        }
        if (projectionDirtyIndex === null && !cloneOrderDirty) return paints.size ? { entries: [], orderedIds: null, paints } : null;
        const entries: MinimapMeasuredEntry[] = [];
        const orderedIds: string[] | null = cloneOrderDirty ? [] : null;
        for (let index = projectionDirtyIndex ?? 0; index < orderedSources.length; index += 1) {
            const source = orderedSources[index];
            if (!source) continue;
            const rawMessageId = source.getAttribute('data-id');
            if (!isMessageId(rawMessageId)) {
                continue;
            }
            const messageId = rawMessageId.trim();
            orderedIds?.push(messageId);
            const geometry = sourceGeometryById.get(messageId);
            if (!geometry) {
                throw new Error('Advanced scroll preview source geometry is incomplete after reconciliation.');
            }
            entries.push({
                messageId,
                source,
                layout: {
                    topRatio: projectAdvancedScrollPosition(geometry.topPx, scrollHeight, 1),
                    heightRatio: projectAdvancedScrollPosition(geometry.heightPx, scrollHeight, 1)
                }
            });
        }
        return { entries, orderedIds, paints };
    };

    const apply = (measurement: AdvancedScrollPreviewDomMinimapMeasurement): boolean => {
        if (isDisposed) return false;
        if (measurement.orderedIds !== null) {
            const present = new Set(measurement.orderedIds);
            for (const [existingId, existingClone] of cloneById) {
                if (present.has(existingId)) continue;
                existingClone.remove();
                cloneById.delete(existingId);
                cloneStateSignatureById.delete(existingId);
                resizeDisposerById.get(existingId)?.();
                resizeDisposerById.delete(existingId);
                observedSourceById.delete(existingId);
                sourceGeometryById.delete(existingId);
            }
        }

        const MAX_NEW_CLONES_PER_FRAME = 256;
        let createdThisSync = 0;
        let hasPendingClones = false;

        for (const entry of measurement.entries) {
            if (cloneById.has(entry.messageId)) continue;
            if (createdThisSync >= MAX_NEW_CLONES_PER_FRAME) {
                hasPendingClones = true;
                continue;
            }
            const created = cloneMinimapMessage(entry.source, entry.layout);
            cloneById.set(entry.messageId, created);
            cloneStateSignatureById.set(entry.messageId, resolveMinimapCloneStateSignature(entry.source, entry.layout));
            createdThisSync += 1;
        }

        for (const entry of measurement.entries) {
            const clone = cloneById.get(entry.messageId);
            if (!clone) continue;
            const stateSignature = resolveMinimapCloneStateSignature(entry.source, entry.layout);
            if (cloneStateSignatureById.get(entry.messageId) !== stateSignature) {
                if (createdThisSync > 0) {
                    earliestDirtyIndex = 0;
                    continue;
                }
                patchMinimapCloneInPlace(clone, entry.source, entry.layout);
                cloneStateSignatureById.set(entry.messageId, stateSignature);
            }
        }
        if (measurement.orderedIds !== null) {
            let currentClone = minimapMessages.firstElementChild;
            for (const messageId of measurement.orderedIds) {
                const clone = cloneById.get(messageId);
                if (!clone) continue;
                if (clone !== currentClone) {
                    minimapMessages.insertBefore(clone, currentClone);
                } else {
                    currentClone = currentClone.nextElementSibling;
                }
            }
        }
        cloneOrderDirty = hasPendingClones;

        for (const [messageId, paint] of measurement.paints) {
            const marker = cloneById.get(messageId);
            if (marker) paint(marker);
        }
        return hasPendingClones || earliestDirtyIndex !== null || (timer === null && dirty.size > 0);
    };

    const hasVisibleContent = (): boolean => {
        for (const clone of minimapMessages.children) {
            if (clone instanceof HTMLElement && !clone.hidden) return true;
        }
        return false;
    };

    function markContent(target: Node, attributes = false): void {
        const source = invalidateMinimapContent(target, messagesRoot, streams, attributes);
        if (source && observedMessageIdBySource.has(source)) invalidate(source);
    }

    const markDirtyFromMutations = (mutations: MutationRecord[]): boolean => {
        if (isDisposed || mutations.length === 0) {
            return false;
        }
        let changed = false;
        for (const mutation of mutations) {
            if (mutation.type === 'attributes' && mutation.attributeName && mutation.target instanceof Element && mutation.oldValue === mutation.target.getAttribute(mutation.attributeName)) continue;
            if (mutation.attributeName === 'data-id' && mutation.target.parentElement === messagesRoot) {
                cloneOrderDirty = true;
                earliestDirtyIndex = 0;
                changed = true;
                continue;
            }
            if (mutationTouchesMessageList(mutation, messagesRoot)) {
                needsFullReconcile = true;
                changed = true;
            }
            if (mutation.target === messagesRoot) continue;
            const attributes = mutation.type === 'attributes';
            if (!attributes || mutation.attributeName === 'data-collapsed' || mutation.attributeName === 'class' || (mutation.attributeName === 'style' && mutation.target instanceof HTMLElement && mutation.target.classList.contains('chat-comparison-turn-track'))) markContent(mutation.target, attributes);
        }
        return changed;
    };

    const markDirtyFromResize = (entries: readonly ResizeObserverEntry[]): void => {
        if (isDisposed) return;
        let dirtyIndex: number | null = null;
        let rootResized = false;
        for (const entry of entries) {
            if (entry.target === messagesRoot) {
                rootResized = true;
                continue;
            }
            const index = entry.target instanceof HTMLElement ? (sourceIndexByElement.get(entry.target) ?? -1) : -1;
            if (index >= 0 && entry.target instanceof HTMLElement) {
                if (!dirty.has(entry.target)) streams.delete(entry.target);
                invalidate(entry.target);
                dirtyIndex = dirtyIndex === null ? index : Math.min(dirtyIndex, index);
            }
        }
        if (dirtyIndex !== null) earliestDirtyIndex = earliestDirtyIndex === null ? dirtyIndex : Math.min(earliestDirtyIndex, dirtyIndex);
        else if (rootResized) needsFullReconcile = true;
    };

    const dispose = (): void => {
        if (isDisposed) {
            return;
        }
        isDisposed = true;
        clearTheme();
        clearLoad();
        if (timer !== null) runtime.clearTimer(timer);
        dirty.clear();
        host.replaceChildren();
        cloneById.clear();
        cloneStateSignatureById.clear();
        for (const resizeDisposer of resizeDisposerById.values()) {
            resizeDisposer();
        }
        resizeDisposerById.clear();
        observedSourceById.clear();
        sourceGeometryById.clear();
        orderedSources = [];
        sourceIndexByElement = new WeakMap();
        observedMessageIdBySource = new WeakMap();
    };

    return { markDirtyFromMutations, markDirtyFromResize, measure, apply, hasVisibleContent, dispose };
};

export { projectAdvancedScrollPosition };

export type { AdvancedScrollPreviewDomMinimapMeasurement };
