/* SoAI - Models page discovery projection and stable promotion [frontend/assets/ts/pages/models/state/modelDiscoveryState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ModelDiscoveryCandidate, ModelDiscoverySnapshot, ModelDiscoveryStatus } from '@core/api/contracts/modelDiscoveryContracts.ts';
import type { StoreItemRecord } from '@core/CollectionsStore.ts';
import type { ModelRecord } from '@core/types/modelTypes.ts';
import type { ResourceIncomingValue, ResourceItem } from '@core/data/ClientDataHub.ts';
import { isModelInManagementInventory, resolveModelDisplayName, resolveModelItemCardId } from '@core/models/modelIdentity.ts';
import { isObject, isString } from '@core/typeGuards.ts';

interface ModelDiscoveryItem extends ResourceItem {
    presentation: 'discovery';
    id: string;
    name: string;
    plugin: string;
    discoveryStatus: ModelDiscoveryStatus | 'stale';
    discoveryReason: string | null;
    catalogModel?: ModelRecord;
}
type ModelPresentationInput = ResourceIncomingValue | StoreItemRecord | ModelRecord | null | undefined;

const isModelDiscoveryItem = (item: ModelPresentationInput): item is ModelDiscoveryItem => isObject(item) && item['presentation'] === 'discovery';

const isModelRecord = (item: ModelPresentationInput): item is ModelRecord => {
    if (!isObject(item) || isModelDiscoveryItem(item)) return false;
    return isString(item['id']) || isString(item['name']) || isString(item['universalId']);
};

const getCatalogModel = (item: ModelPresentationInput): ModelRecord | null => (isModelDiscoveryItem(item) ? (item.catalogModel ?? null) : isModelRecord(item) ? item : null);

const resolveModelsItemId = (item: ModelPresentationInput): string => {
    if (!isObject(item)) return '';
    if (isModelDiscoveryItem(item)) return item.catalogModel ? resolveModelItemCardId(item.catalogModel) : item.id;
    return isModelRecord(item) ? resolveModelItemCardId(item) : '';
};

const candidateItem = (candidate: ModelDiscoveryCandidate, fresh: boolean): ModelDiscoveryItem => ({
    presentation: 'discovery',
    id: candidate.id,
    name: candidate.name,
    plugin: candidate.plugin,
    discoveryStatus: fresh ? candidate.status : 'stale',
    discoveryReason: candidate.reason
});

const replacesCatalogModel = (candidate: ModelDiscoveryCandidate | undefined): candidate is ModelDiscoveryCandidate => candidate?.status === 'cleanup_pending' || (candidate?.status === 'rejected' && candidate.reason !== 'runtime_unavailable');

const artifactPresentationKey = (plugin: string, artifactId: string): string => `discovery:${plugin}:${artifactId}`;

const selectOrdinalPrimaryModelId = (identifiers: readonly string[]): string | undefined => {
    let primary: string | undefined;
    for (const identifier of identifiers) {
        if (primary === undefined || identifier < primary) primary = identifier;
    }
    return primary;
};

class ModelsDiscoveryProjection {
    #snapshot: ModelDiscoverySnapshot | null = null;
    #fresh = true;
    readonly #bindings = new Map<string, string>();
    readonly #primaries = new Map<string, string>();
    readonly #promoted = new Map<string, string>();
    #visibleCandidates = new Set<string>();

    #bindPrimary(presentationId: string, modelId: string): void {
        const previous = this.#primaries.get(presentationId);
        if (previous && previous !== modelId) this.#bindings.delete(previous);
        const previousPresentation = this.#bindings.get(modelId);
        if (previousPresentation && previousPresentation !== presentationId) this.#primaries.delete(previousPresentation);
        this.#primaries.set(presentationId, modelId);
        this.#bindings.set(modelId, presentationId);
    }

    accept(snapshot: ModelDiscoverySnapshot): boolean {
        if (this.#snapshot && snapshot.instanceId === this.#snapshot.instanceId && (snapshot.generation < this.#snapshot.generation || snapshot.revision <= this.#snapshot.revision)) return false;
        if (snapshot.instanceId !== this.#snapshot?.instanceId || snapshot.generation !== this.#snapshot.generation) {
            this.#promoted.clear();
            this.#visibleCandidates.clear();
        }
        this.#snapshot = snapshot;
        for (const candidate of snapshot.candidates) {
            const primary = selectOrdinalPrimaryModelId(candidate.modelIds);
            if (primary) this.#bindPrimary(candidate.id, primary);
        }
        return true;
    }

    setFresh(fresh: boolean): boolean {
        if (this.#fresh === fresh) return false;
        this.#fresh = fresh;
        return true;
    }

    get updatedAtMs(): number | null {
        return this.#snapshot?.updatedAtMs ?? null;
    }

    get awaitingCatalog(): ModelDiscoverySnapshot | null {
        return this.#fresh && this.#snapshot?.running === false && this.#visibleCandidates.size > 0 ? this.#snapshot : null;
    }

    confirmCatalog(snapshot: ModelDiscoverySnapshot): boolean {
        if (this.awaitingCatalog !== snapshot) return false;
        this.#visibleCandidates.clear();
        return true;
    }

    project(catalogItems: readonly ResourceItem[]): ResourceItem[] {
        const items = catalogItems.filter(isModelInManagementInventory);
        const modelIds = new Set(items.map((item) => (isModelRecord(item) ? resolveModelItemCardId(item) : '')));
        const candidates = this.#snapshot?.candidates ?? [];
        const byArtifact = new Map(candidates.map((candidate) => [artifactPresentationKey(candidate.plugin, candidate.artifactId), candidate]));
        const artifactModels = new Map<string, string[]>();
        for (const item of items) {
            if (!isModelRecord(item) || !item.discoveryArtifactId || !item.plugin) continue;
            const artifactKey = artifactPresentationKey(item.plugin, item.discoveryArtifactId);
            const identifiers = artifactModels.get(artifactKey) ?? [];
            identifiers.push(resolveModelItemCardId(item));
            artifactModels.set(artifactKey, identifiers);
        }
        for (const [artifactKey, identifiers] of artifactModels) {
            const candidate = byArtifact.get(artifactKey);
            const primary = (candidate ? selectOrdinalPrimaryModelId(candidate.modelIds) : undefined) ?? selectOrdinalPrimaryModelId(identifiers);
            if (primary) this.#bindPrimary(candidate?.id ?? artifactKey, primary);
        }
        const expectedIds = new Set(candidates.flatMap((candidate) => candidate.modelIds));
        for (const [identifier, presentationId] of this.#bindings) {
            if (!modelIds.has(identifier) && !expectedIds.has(identifier)) {
                this.#bindings.delete(identifier);
                this.#primaries.delete(presentationId);
            }
        }
        const blockedModels = new Map<string, ModelDiscoveryCandidate>();
        for (const candidate of this.#fresh ? candidates : []) {
            if (!replacesCatalogModel(candidate)) continue;
            for (const identifier of candidate.modelIds) blockedModels.set(identifier, candidate);
        }
        const projected: ResourceItem[] = items.map((item) => {
            if (!this.#fresh || !isModelRecord(item)) return item;
            const candidate = item.plugin && item.discoveryArtifactId ? byArtifact.get(artifactPresentationKey(item.plugin, item.discoveryArtifactId)) : blockedModels.get(resolveModelsItemId(item));
            if (!replacesCatalogModel(candidate)) return item;
            return { ...candidateItem(candidate, this.#fresh), id: this.presentationKey(item), name: resolveModelDisplayName(item), catalogModel: item };
        });
        const visibleCandidates = new Set<string>();
        const running = this.#snapshot?.running === true;
        for (const candidate of candidates) {
            const primary = this.#primaries.get(candidate.id) ?? selectOrdinalPrimaryModelId(candidate.modelIds);
            if (primary && modelIds.has(primary)) {
                this.#promoted.set(candidate.id, primary);
                continue;
            }
            if (candidate.status === 'ready') {
                if (!candidate.modelIds.length || this.#promoted.get(candidate.id) === primary || (!running && !this.#visibleCandidates.has(candidate.id))) continue;
                visibleCandidates.add(candidate.id);
            } else if (running && candidate.status === 'inspecting') {
                visibleCandidates.add(candidate.id);
            }
            projected.push(candidateItem(candidate, this.#fresh));
        }
        this.#visibleCandidates = visibleCandidates;
        return projected;
    }

    presentationKey(item: ModelPresentationInput): string {
        const identifier = resolveModelsItemId(item);
        return this.#bindings.get(identifier) ?? identifier;
    }

    clear(): void {
        this.#snapshot = null;
        this.#fresh = true;
        this.#bindings.clear();
        this.#primaries.clear();
        this.#promoted.clear();
        this.#visibleCandidates.clear();
    }
}

export { getCatalogModel, isModelRecord, isModelDiscoveryItem, resolveModelsItemId, ModelsDiscoveryProjection };
export type { ModelDiscoveryItem };
