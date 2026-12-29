/* SoAI - Measured and estimated row heights for windowed tables [frontend/assets/ts/core/ui/tables/windowedRowHeights.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

interface WindowedRowHeight {
    height: number;
    group: string;
}

const DEFAULT_ROW_HEIGHT_PX = 32;
const MAXIMUM_HEIGHT_SAMPLES = 64;

class WindowedRowHeights<TItem> {
    readonly #resolveKey: (item: TItem) => string;
    readonly #resolveGroup: (item: TItem) => string;
    readonly #heights = new Map<string, WindowedRowHeight>();
    readonly #groupHeights = new Map<string, number>();
    #estimate = DEFAULT_ROW_HEIGHT_PX;

    constructor(resolveKey: (item: TItem) => string, resolveGroup: (item: TItem) => string) {
        this.#resolveKey = resolveKey;
        this.#resolveGroup = resolveGroup;
    }

    read(item: TItem): number {
        return this.#heights.get(this.#resolveKey(item))?.height ?? this.#groupHeights.get(this.#resolveGroup(item)) ?? this.#estimate;
    }

    record(item: TItem, height: number): void {
        if (height > 0) this.#heights.set(this.#resolveKey(item), { height, group: this.#resolveGroup(item) });
    }

    commit(): void {
        const groups = new Map<string, { total: number; count: number }>();
        let total = 0;
        for (const { height, group } of this.#heights.values()) {
            const entry = groups.get(group) ?? { total: 0, count: 0 };
            entry.total += height;
            entry.count += 1;
            groups.set(group, entry);
            total += height;
        }
        this.#groupHeights.clear();
        for (const [group, entry] of groups) this.#groupHeights.set(group, entry.total / entry.count);
        if (this.#heights.size > 0) this.#estimate = total / this.#heights.size;
    }

    retain(items: readonly TItem[]): void {
        const alive = new Set(items.map((item) => this.#resolveKey(item)));
        for (const key of this.#heights.keys()) {
            if (!alive.has(key)) this.#heights.delete(key);
        }
    }

    resolveUnmeasuredGroupIndexes(items: readonly TItem[]): readonly number[] {
        const pending = new Map<string, number>();
        items.forEach((item, index) => {
            const group = this.#resolveGroup(item);
            if (!this.#groupHeights.has(group) && !pending.has(group)) pending.set(group, index);
        });
        return [...pending.values()].slice(0, MAXIMUM_HEIGHT_SAMPLES);
    }

    clear(): void {
        this.#heights.clear();
        this.#groupHeights.clear();
    }
}

export { WindowedRowHeights };
