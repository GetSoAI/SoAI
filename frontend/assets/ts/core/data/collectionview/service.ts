/* SoAI - Shared data collection view service [frontend/assets/ts/core/data/collectionview/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { type ClientDataHub, type ResourceOperation, type ResourceSnapshot } from '@core/data/ClientDataHub.ts';
import { requireClientDataHub } from '@core/data/clientdatahub/runtime.ts';
import { createCollectionRuntime, createCollectionRenderer, resolveCollectionTrackBy, resolveRefreshReason } from '@core/data/collectionview/effects.ts';
import type { CollectionCriteria, CollectionRuntime, CollectionRuntimeHost, CollectionItem, CollectionViewHost, CollectionViewOptions, FilterFunction, PreparePresentationFunction, PresentationFingerprintFunction, ProjectItemsFunction, RefreshContext, SortFunction, TrackByFunction } from '@core/data/collectionview/types.ts';
import { scheduleRequiredRender } from '@core/runtime/animationFrames.ts';
import { isArray, isFunction, isNullOrUndefined, isObject, isString } from '@core/typeGuards.ts';

const VIEW_MODE_REFRESH_REASON = 'view-mode';

class CollectionView implements CollectionRuntimeHost {
    resource: string;
    host: CollectionViewHost;
    trackBy: TrackByFunction;
    presentationKey: TrackByFunction;
    presentationKeys = new Map<string, string>();
    presentationFingerprint: PresentationFingerprintFunction | null;
    projectItems: ProjectItemsFunction | null;
    hub: ClientDataHub;
    filterFunctionValue: FilterFunction | null = null;
    sortFunctionValue: SortFunction | null = null;
    allItems: CollectionItem[] = [];
    filteredItems: CollectionItem[] = [];
    itemLookup = new Map<string, CollectionItem>();
    presentationFingerprints = new Map<string, string>();
    authoritativeIds: string[] = [];
    orderedIds: string[] = [];
    cancelRefresh: (() => void) | null = null;
    pendingRefreshContext: { reason: string } | null = null;
    onSnapshot: ((snapshot: ResourceSnapshot) => void) | null;
    preparePresentation: PreparePresentationFunction | null;
    onRefresh: ((context: RefreshContext) => void) | null;
    pendingDirtyIds = new Set<string>();
    renderer: ReturnType<typeof createCollectionRenderer>;
    unsubscribe: () => void;
    collectionRuntime: CollectionRuntime;
    authoritativeRevision = -1;
    hasPresentedSnapshot = false;

    constructor({ resource, host, trackBy, presentationKey, presentationFingerprint, projectItems, hub, renderItem, loadingLabel, resolveContainer, resolveItemIdentifier, resolveEmptyState, onSnapshot = null, preparePresentation = null, onRefresh = null, onCommit = null }: CollectionViewOptions) {
        if (!isString(resource) || !resource.trim()) throw new Error('CollectionView requires a resource identifier');
        if (!isObject(host)) throw new Error('CollectionView requires a host reference');
        this.resource = resource.trim();
        this.host = host;
        this.trackBy = resolveCollectionTrackBy(trackBy);
        this.presentationKey = presentationKey ?? this.trackBy;
        this.presentationFingerprint = isFunction(presentationFingerprint) ? presentationFingerprint : null;
        this.projectItems = projectItems ?? null;
        this.hub = hub ?? requireClientDataHub();
        this.onSnapshot = isFunction(onSnapshot) ? onSnapshot : null;
        this.preparePresentation = isFunction(preparePresentation) ? preparePresentation : null;
        this.onRefresh = isFunction(onRefresh) ? onRefresh : null;
        this.renderer = createCollectionRenderer({ resource: this.resource, renderItem, loadingLabel, resolveContainer, resolveItemIdentifier, resolveEmptyState, onCommit });
        const snapshotCallback = this.onSnapshot;
        this.unsubscribe = this.hub.subscribe(this.resource, (snapshot): void => {
            this.#syncSnapshot(snapshot);
            snapshotCallback?.(snapshot);
        });
        this.collectionRuntime = createCollectionRuntime(this);
    }

    dispose(): void {
        this.unsubscribe();
        this.renderer.dispose();
        this.cancelRefresh?.();
        this.cancelRefresh = null;
        this.pendingRefreshContext = null;
        this.filterFunctionValue = null;
        this.sortFunctionValue = null;
        this.preparePresentation = null;
        this.projectItems = null;
        this.allItems = [];
        this.filteredItems = [];
        this.orderedIds = [];
        this.authoritativeIds = [];
        this.itemLookup.clear();
        this.presentationKeys.clear();
        this.presentationFingerprints.clear();
        this.pendingDirtyIds.clear();
    }

    applyCriteria(criteria: CollectionCriteria = {}): CollectionItem[] {
        if (Object.hasOwn(criteria, 'filter')) this.filterFunctionValue = isFunction(criteria.filter) ? criteria.filter : null;
        if (Object.hasOwn(criteria, 'sort')) this.sortFunctionValue = isFunction(criteria.sort) ? criteria.sort : null;
        return this.refresh({ reason: 'criteria', resetScroll: criteria.resetScroll === true });
    }

    refresh(context: { reason?: string; resetScroll?: boolean } = {}): CollectionItem[] {
        const filtered = this.allItems.filter((item) => this.filterFunctionValue === null || this.filterFunctionValue(item));
        if (this.sortFunctionValue !== null) filtered.sort(this.sortFunctionValue);
        const orderedIds: string[] = [];
        const filteredLookup = new Map<string, CollectionItem>();
        for (const item of filtered) {
            const identifier = this.presentationKey(item);
            if (identifier === null) throw new Error(`CollectionView ${this.resource} item identity is required`);
            if (filteredLookup.has(identifier)) throw new Error(`CollectionView ${this.resource} item identity is duplicate: ${identifier}`);
            orderedIds.push(identifier);
            filteredLookup.set(identifier, item);
        }
        const reason = resolveRefreshReason(context.reason);
        const preparedDirtyIds = this.preparePresentation?.({ filtered: Object.freeze(filtered.slice()), orderedIds: Object.freeze(orderedIds.slice()), itemLookup: filteredLookup, reason }) ?? [];
        for (const preparedIdentifier of preparedDirtyIds) {
            const identifier = this.presentationKeys.get(preparedIdentifier) ?? preparedIdentifier;
            if (!filteredLookup.has(identifier)) throw new Error(`CollectionView ${this.resource} presentation preparation returned unknown item identity: ${identifier}`);
            this.pendingDirtyIds.add(identifier);
        }
        const dirtyIds = this.#consumeDirtyIds();
        this.filteredItems = filtered;
        this.orderedIds = orderedIds;
        this.renderer.update({ ids: orderedIds, lookup: filteredLookup, dirtyIds, resetScroll: context.resetScroll === true, animateLayout: reason !== VIEW_MODE_REFRESH_REASON });
        const refreshContext: RefreshContext = Object.freeze({
            filtered: Object.freeze(filtered.slice()),
            orderedIds: Object.freeze(orderedIds.slice()),
            itemLookup: filteredLookup,
            dirtyIds: Object.freeze(dirtyIds),
            filteredCount: filtered.length,
            totalCount: this.allItems.length,
            reason
        });
        this.onRefresh?.(refreshContext);
        return filtered.slice();
    }

    getCollectionRuntime(): CollectionRuntime {
        return this.collectionRuntime;
    }

    upsertLocal(item: CollectionItem): CollectionItem | null {
        if (!item) return null;
        this.hub.applyLocalOperation(this.resource, { type: 'upsert', item });
        return item;
    }

    removeLocal(id: string): boolean {
        if (isNullOrUndefined(id)) return false;
        const item = this.itemLookup.get(id);
        const sourceId = item ? this.trackBy(item) : id;
        if (sourceId === null) throw new Error(`CollectionView ${this.resource} source identity is required`);
        this.hub.applyLocalOperation(this.resource, { type: 'remove', id: sourceId });
        return true;
    }

    replaceLocal(items: CollectionItem[]): CollectionItem[] {
        const list = isArray(items) ? items : [];
        this.hub.applyLocalOperation(this.resource, { type: 'replace', items: list });
        return list;
    }

    applyOperations(operations: ResourceOperation | ResourceOperation[]): void {
        for (const operation of isArray(operations) ? operations : [operations]) this.hub.applyLocalOperation(this.resource, operation);
    }

    markDirty(ids: string[] = []): void {
        if (ids.length === 0) return;
        for (const identifier of ids) this.pendingDirtyIds.add(this.presentationKeys.get(identifier) ?? identifier);
        this.#scheduleRefresh({ reason: 'presentation-dirty' });
    }

    async revealItem(id: string): Promise<boolean> {
        this.flushPendingRefresh();
        return await this.renderer.reveal(this.presentationKeys.get(id) ?? id);
    }

    rebuildForViewMode(): void {
        this.refresh({ reason: VIEW_MODE_REFRESH_REASON });
    }

    prepareForViewModeChange(): void {
        this.renderer.prepareForViewModeChange();
    }

    flushPendingRefresh(): void {
        if (this.cancelRefresh === null) {
            if (this.pendingRefreshContext) throw new Error(`CollectionView ${this.resource} pending refresh requires scheduled rendering`);
            return;
        }
        this.cancelRefresh();
        this.cancelRefresh = null;
        this.#runPendingRefresh();
    }

    async awaitInitialCommit(signal: AbortSignal | null): Promise<boolean> {
        return await this.renderer.awaitInitialCommit(signal);
    }

    refreshProjection(): void {
        this.#syncSnapshot(this.hub.snapshot(this.resource), true);
    }

    #syncSnapshot(snapshot: ResourceSnapshot, forceProjection = false): void {
        const authoritativeChanged = snapshot.authoritativeRevision !== this.authoritativeRevision;
        const hasItemChanges = snapshot.diff.added.length > 0 || snapshot.diff.updated.length > 0 || snapshot.diff.removed.length > 0;
        if (!forceProjection && !snapshot.hasAuthoritativeSnapshot && !hasItemChanges) return;
        if (!forceProjection && !authoritativeChanged && !hasItemChanges) return;
        const sourceItems = isArray(snapshot.items) ? snapshot.items.slice() : [];
        const nextItems = this.projectItems ? this.projectItems(sourceItems) : sourceItems;
        const nextLookup = new Map<string, CollectionItem>();
        const nextFingerprints = new Map<string, string>();
        const nextPresentationKeys = new Map<string, string>();
        const nextAuthoritativeIds: string[] = [];
        const dirtyIds: string[] = [];
        for (const item of nextItems) {
            const sourceIdentifier = this.trackBy(item);
            const identifier = this.presentationKey(item);
            if (sourceIdentifier === null || identifier === null) throw new Error(`CollectionView ${this.resource} item identity is required`);
            if (nextLookup.has(identifier) || nextPresentationKeys.has(sourceIdentifier) || (sourceIdentifier !== identifier && nextLookup.has(sourceIdentifier))) throw new Error(`CollectionView ${this.resource} item identity is duplicate: ${identifier}`);
            nextLookup.set(identifier, item);
            nextLookup.set(sourceIdentifier, item);
            nextPresentationKeys.set(sourceIdentifier, identifier);
            nextAuthoritativeIds.push(identifier);
            if (this.presentationFingerprint === null && this.presentationKeys.get(sourceIdentifier) !== identifier) dirtyIds.push(identifier);
            if (this.presentationFingerprint !== null) {
                const fingerprint = this.presentationFingerprint(item);
                if (!isString(fingerprint)) throw new Error(`CollectionView ${this.resource} presentation fingerprint must be a string`);
                nextFingerprints.set(identifier, fingerprint);
                if (this.presentationFingerprints.get(identifier) !== fingerprint) dirtyIds.push(identifier);
            }
        }
        const identitiesChanged = nextAuthoritativeIds.length !== this.authoritativeIds.length || nextAuthoritativeIds.some((identifier, index) => this.authoritativeIds[index] !== identifier);
        this.authoritativeRevision = snapshot.authoritativeRevision;
        this.allItems = nextItems;
        this.itemLookup = nextLookup;
        this.presentationKeys = nextPresentationKeys;
        this.authoritativeIds = nextAuthoritativeIds;
        this.presentationFingerprints = nextFingerprints;
        const presentationChanged = !this.hasPresentedSnapshot || identitiesChanged || dirtyIds.length > 0;
        this.hasPresentedSnapshot = true;
        for (const identifier of dirtyIds) this.pendingDirtyIds.add(identifier);
        if (this.presentationFingerprint === null) {
            for (const identifier of snapshot.diff.updated) this.pendingDirtyIds.add(this.presentationKeys.get(identifier) ?? identifier);
        }
        if (presentationChanged || this.presentationFingerprint === null) {
            this.#scheduleRefresh({ reason: snapshot.authoritativeReason ?? 'collection-update' });
            if (identitiesChanged && this.presentationKey !== this.trackBy && this.orderedIds.length > 0) this.flushPendingRefresh();
            return;
        }
        this.#synchronizeEquivalentSnapshot();
    }

    #synchronizeEquivalentSnapshot(): void {
        if (this.cancelRefresh !== null) return;
        const filteredLookup = new Map<string, CollectionItem>();
        const filteredItems: CollectionItem[] = [];
        for (const identifier of this.orderedIds) {
            const item = this.itemLookup.get(identifier);
            if (item === undefined) throw new Error(`CollectionView ${this.resource} filtered identity is missing: ${identifier}`);
            filteredLookup.set(identifier, item);
            filteredItems.push(item);
        }
        this.filteredItems = filteredItems;
        this.renderer.update({ ids: this.orderedIds, lookup: filteredLookup, dirtyIds: [], synchronizeLookupOnly: true });
    }

    #consumeDirtyIds(): string[] {
        const dirtyIds = Array.from(this.pendingDirtyIds);
        this.pendingDirtyIds.clear();
        return dirtyIds;
    }

    #scheduleRefresh(context: { reason: string }): void {
        this.pendingRefreshContext = context;
        if (this.cancelRefresh !== null) return;
        this.cancelRefresh = scheduleRequiredRender(() => {
            this.cancelRefresh = null;
            this.#runPendingRefresh();
        });
    }

    #runPendingRefresh(): void {
        const pending = this.pendingRefreshContext;
        this.pendingRefreshContext = null;
        if (!pending) throw new Error(`CollectionView ${this.resource} refresh handle requires pending context`);
        this.refresh(pending);
    }
}

export { CollectionView };
export type { CollectionRuntime, CollectionItem, CollectionViewOptions, RefreshContext, TrackByFunction };
