/* SoAI - Settings page dirty state manager [frontend/assets/ts/pages/settings/controllers/page/SettingsDirtyStateManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { FieldStateTracker } from '@core/forms/fieldStateTracker.ts';
import { createSettingsConfigFieldKey, createSettingsManualFieldKey, parseSettingsFieldKey } from '@core/settings/settingsFieldKeys.ts';
import { isJsonValue, type JsonValue } from '@core/types/jsonValues.ts';
import type { SettingsDirtyStateSurface, SettingsPageState } from '@pages/settings/controllers/page/state.ts';
import type { PageDom } from '@core/routing/pages/basepagecore/PageDom.ts';

interface SettingsDirtyStateDependencies {
    pageDom: PageDom;
    getData(element: Element, key: string): string | null;
}

class SettingsDirtyStateManager implements SettingsDirtyStateSurface {
    readonly #dependencies: SettingsDirtyStateDependencies;
    readonly #state: SettingsPageState;
    readonly #configSurfaceIndex = new Map<string, Element[]>();
    readonly #fieldKeySurfaceIndex = new Map<string, Element[]>();
    readonly #indexedSurfaces: Element[] = [];
    #tracker: FieldStateTracker;
    #surfaceIndexRoot: Element | null = null;

    constructor(dependencies: SettingsDirtyStateDependencies, state: SettingsPageState) {
        this.#dependencies = dependencies;
        this.#state = state;
        this.#tracker = this.#createTracker();
    }

    initialize(): void {
        this.#clearSurfaceIndex();
        this.#tracker = this.#createTracker();
    }

    syncConfigField(path: string, valid: boolean, composing = false): void {
        this.#ensureSurfaceIndex();
        const fieldKey = createSettingsConfigFieldKey(path);
        this.#tracker.markEdited(fieldKey);
        this.#tracker.setComposing(fieldKey, composing);
        this.#tracker.setInvalid(fieldKey, valid || composing ? null : 'invalid');
        this.#tracker.update(fieldKey);
    }

    syncUiPreferenceField(sourceKey: string): void {
        this.#ensureSurfaceIndex();
        for (const fieldKey of this.#fieldKeySurfaceIndex.keys()) {
            const parsed = parseSettingsFieldKey(fieldKey);
            if (parsed?.fieldType === 'ui' && parsed.sourceKey === sourceKey) {
                this.#refreshFieldState(fieldKey);
            }
        }
    }

    syncManualField(key: string, modified: boolean, valid: boolean): void {
        this.#ensureSurfaceIndex();
        const fieldKey = createSettingsManualFieldKey(key);
        this.#tracker.setInvalid(fieldKey, valid ? null : 'invalid');
        this.#tracker.setModified(fieldKey, modified);
    }

    clearManualField(key: string): void {
        this.#ensureSurfaceIndex();
        this.#tracker.clear(createSettingsManualFieldKey(key));
    }

    refreshRenderedFields(): void {
        this.#rebuildSurfaceIndex();
        for (const path of this.#configSurfaceIndex.keys()) {
            this.#refreshFieldState(createSettingsConfigFieldKey(path));
        }
        for (const fieldKey of this.#fieldKeySurfaceIndex.keys()) {
            const parsed = parseSettingsFieldKey(fieldKey);
            if (parsed?.fieldType === 'ui') {
                this.#refreshFieldState(fieldKey);
            }
        }
        this.#tracker.reapplyDomState();
    }

    #refreshFieldState(fieldKey: string): void {
        if (!this.#tracker.trackedKeys.has(fieldKey)) this.#tracker.clear(fieldKey);
        this.#tracker.update(fieldKey);
    }

    clearAll(): void {
        if (this.#tracker.trackedKeys.size) this.#ensureSurfaceIndex();
        this.#tracker.clearAll();
        this.#clearSurfaceIndex();
    }

    get protectionRevision(): number {
        return this.#tracker.protectionRevision;
    }

    hasPendingChanges(): boolean {
        return Array.from(this.#tracker.trackedKeys).some((key) => parseSettingsFieldKey(key)?.fieldType !== 'manual' && this.#tracker.hasPendingEdit(key));
    }

    hasInvalidFields(): boolean {
        return !this.#tracker.isValid();
    }

    #createTracker(): FieldStateTracker {
        return new FieldStateTracker({
            getElement: (key: string): Element | null => this.#resolveElements(key)[0] ?? null,
            getElements: (key: string): Element[] => this.#resolveElements(key),
            getCurrentValue: (key: string): JsonValue | undefined => this.#resolveValue(key, 'current'),
            getOriginalValue: (key: string): JsonValue | undefined => this.#resolveValue(key, 'original'),
            comparator: (current: JsonValue | null | undefined, original: JsonValue | null | undefined, key: string): boolean => {
                if (!isJsonValue(current) || !isJsonValue(original)) {
                    return current === original;
                }
                return this.#areValuesEqual(key, current, original);
            }
        });
    }

    #resolveElements(fieldKey: string): Element[] {
        const parsed = parseSettingsFieldKey(fieldKey);
        if (!parsed) {
            return [];
        }
        if (parsed.fieldType === 'config') {
            return this.#configSurfaceIndex.get(parsed.sourceKey) ?? [];
        }
        return this.#fieldKeySurfaceIndex.get(fieldKey) ?? [];
    }

    #ensureSurfaceIndex(): void {
        const root = this.#dependencies.pageDom.resolveContext();
        if (this.#surfaceIndexRoot !== root || this.#indexedSurfaces.some((surface) => !root.contains(surface))) {
            this.#rebuildSurfaceIndex(root);
        }
    }

    #rebuildSurfaceIndex(root = this.#dependencies.pageDom.resolveContext()): void {
        this.#clearSurfaceIndex();
        for (const surface of this.#dependencies.pageDom.query('.setting-change-surface', root)) {
            this.#indexedSurfaces.push(surface);
            const surfacePath = this.#dependencies.getData(surface, 'path');
            if (surfacePath) {
                this.#appendIndexedSurface(this.#configSurfaceIndex, surfacePath, surface);
            }
            const fieldKey = this.#dependencies.getData(surface, 'fieldKey');
            if (fieldKey) {
                this.#appendIndexedSurface(this.#fieldKeySurfaceIndex, fieldKey, surface);
            }
            for (const element of this.#dependencies.pageDom.query('[data-path]', surface)) {
                const path = this.#dependencies.getData(element, 'path');
                if (path) {
                    this.#appendIndexedSurface(this.#configSurfaceIndex, path, surface);
                }
            }
        }
        this.#surfaceIndexRoot = root;
    }

    #clearSurfaceIndex(): void {
        this.#configSurfaceIndex.clear();
        this.#fieldKeySurfaceIndex.clear();
        this.#indexedSurfaces.length = 0;
        this.#surfaceIndexRoot = null;
    }

    #appendIndexedSurface(index: Map<string, Element[]>, key: string, surface: Element): void {
        const existing = index.get(key);
        if (existing) {
            if (!existing.includes(surface)) {
                existing.push(surface);
            }
            return;
        }
        index.set(key, [surface]);
    }

    #resolveValue(fieldKey: string, version: 'current' | 'original'): JsonValue | undefined {
        const parsed = parseSettingsFieldKey(fieldKey);
        if (!parsed || parsed.fieldType === 'manual') return undefined;
        const manager = parsed.fieldType === 'ui' ? this.#state.uiPrefsManager : this.#state.configManager;
        if (!manager) throw new Error(`Settings ${parsed.fieldType} manager is not initialized`);
        return version === 'current' ? manager.getValue(parsed.sourceKey) : manager.getOriginalValue(parsed.sourceKey);
    }

    #areValuesEqual(fieldKey: string, current: JsonValue | undefined, original: JsonValue | undefined): boolean {
        const parsed = parseSettingsFieldKey(fieldKey);
        const manager = parsed?.fieldType === 'ui' ? this.#state.uiPrefsManager : this.#state.configManager;
        if (!manager) {
            return current === original;
        }
        return manager.areValuesEqual(current, original);
    }
}

export { SettingsDirtyStateManager };
export type { SettingsDirtyStateDependencies };
