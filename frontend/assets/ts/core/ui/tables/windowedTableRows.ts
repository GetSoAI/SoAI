/* SoAI - Viewport-bounded table body rows with stable scroll extent [frontend/assets/ts/core/ui/tables/windowedTableRows.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncStyleProperty } from '@core/dom/patching.ts';
import { getCancelAnimationFrame, getDocument, getRequestAnimationFrame } from '@core/environment/public.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { WindowedRowHeights } from '@core/ui/tables/windowedRowHeights.ts';

interface WindowedTableRowsOptions<TItem> {
    table: HTMLTableElement;
    tbody: HTMLTableSectionElement;
    scroller: HTMLElement;
    columnCount: number;
    resolveKey: (item: TItem) => string;
    resolveHeightGroup: (item: TItem) => string;
}

type WindowedRowRenderer<TItem> = (item: TItem, index: number) => HTMLTableRowElement;

interface WindowedRowRange {
    first: number;
    last: number;
}

interface WindowedRowAnchor {
    row: HTMLTableRowElement;
    top: number;
}

const WINDOWED_TABLE_SCROLLER_ATTRIBUTE = 'data-windowed-table-scroller';
const WINDOWED_TABLE_SPACER_CLASS = 'windowed-table-spacer';
const WINDOWED_TABLE_SPACER_HEIGHT_PROPERTY = '--windowed-table-spacer-height';
const HIDDEN_SCROLLER_ROW_COUNT = 24;
const MINIMUM_OVERSCAN_PX = 480;
const SCROLL_ANCHOR_THRESHOLD_PX = 0.5;
const PRESENCE_SUSPENDED_ATTRIBUTE = 'data-presence-suspended';

const createSpacerRow = (columnCount: number): HTMLTableRowElement => {
    const row = getDocument().createElement('tr');
    row.className = WINDOWED_TABLE_SPACER_CLASS;
    row.setAttribute('aria-hidden', 'true');
    const cell = getDocument().createElement('td');
    cell.colSpan = columnCount;
    row.appendChild(cell);
    return row;
};

const syncSpacerHeight = (spacer: HTMLTableRowElement, height: number): void => {
    syncStyleProperty(spacer, WINDOWED_TABLE_SPACER_HEIGHT_PROPERTY, `${String(height)}px`);
};

class WindowedTableRows<TItem> {
    readonly #options: WindowedTableRowsOptions<TItem>;
    readonly #leadingSpacer: HTMLTableRowElement;
    readonly #trailingSpacer: HTMLTableRowElement;
    readonly #heights: WindowedRowHeights<TItem>;
    readonly #handleScroll = (): void => this.#schedule();
    readonly #resizeObserver: ResizeObserver | null;
    #items: readonly TItem[] = [];
    #knownKeys: ReadonlySet<string> = new Set();
    #renderRow: WindowedRowRenderer<TItem> | null = null;
    #range: WindowedRowRange | null = null;
    #mountedRows: readonly HTMLTableRowElement[] = [];
    #mountedKeys: readonly string[] = [];
    #stale = true;
    #observedWidth = -1;
    #frameId: number | null = null;
    #anchorSuspended = false;

    constructor(options: WindowedTableRowsOptions<TItem>) {
        this.#options = options;
        this.#heights = new WindowedRowHeights(options.resolveKey, options.resolveHeightGroup);
        this.#leadingSpacer = createSpacerRow(options.columnCount);
        this.#trailingSpacer = createSpacerRow(options.columnCount);
        options.scroller.setAttribute(WINDOWED_TABLE_SCROLLER_ATTRIBUTE, 'true');
        options.scroller.addEventListener('scroll', this.#handleScroll, { passive: true });
        this.#resizeObserver = typeof ResizeObserver === 'function' ? new ResizeObserver(() => this.#handleResize()) : null;
        this.#resizeObserver?.observe(options.scroller);
    }

    get tbody(): HTMLTableSectionElement {
        return this.#options.tbody;
    }

    suspendNextAnchor(): void {
        this.#anchorSuspended = true;
    }

    sync(items: readonly TItem[], renderRow: WindowedRowRenderer<TItem>): void {
        const nextKeys = new Set(items.map((item) => this.#options.resolveKey(item)));
        this.#items = items;
        this.#renderRow = renderRow;
        this.#options.table.setAttribute('aria-rowcount', String(items.length + 1));
        this.#heights.retain(items);
        this.#stale = true;
        this.#render(false, nextKeys);
        this.#sampleUnmeasuredGroups();
        this.#knownKeys = nextKeys;
    }

    release(): void {
        this.#cancelFrame();
        this.#items = [];
        this.#knownKeys = new Set();
        this.#renderRow = null;
        this.#range = null;
        this.#stale = true;
        this.#mountedRows = [];
        this.#mountedKeys = [];
        this.#options.table.removeAttribute('aria-rowcount');
    }

    dispose(): void {
        this.release();
        this.#resizeObserver?.disconnect();
        this.#options.scroller.removeEventListener('scroll', this.#handleScroll);
        this.#options.scroller.removeAttribute(WINDOWED_TABLE_SCROLLER_ATTRIBUTE);
        this.#heights.clear();
    }

    #releaseRealizedRowPresence(rows: readonly HTMLTableRowElement[]): void {
        if (rows.length === 0) return;
        queueMicrotask(() => {
            for (const row of rows) row.removeAttribute(PRESENCE_SUSPENDED_ATTRIBUTE);
        });
    }

    #schedule(): void {
        if (this.#frameId !== null || this.#items.length === 0) return;
        this.#frameId = getRequestAnimationFrame()(() => {
            this.#frameId = null;
            if (this.#options.tbody.isConnected && this.#items.length > 0) this.#render(true);
        });
    }

    #cancelFrame(): void {
        if (this.#frameId !== null) getCancelAnimationFrame()(this.#frameId);
        this.#frameId = null;
    }

    #handleResize(): void {
        const width = this.#options.scroller.clientWidth;
        if (width !== this.#observedWidth) {
            this.#observedWidth = width;
            this.#heights.clear();
            this.#stale = true;
        }
        this.#schedule();
    }

    #readBodyOffset(): number {
        const { scroller, tbody } = this.#options;
        return measureLayoutBox(tbody).top - measureLayoutBox(scroller).top - scroller.clientTop + scroller.scrollTop;
    }

    #resolveFocusedIndex(): number | null {
        const active = this.#options.tbody.ownerDocument.activeElement;
        if (!active || !this.#options.tbody.contains(active)) return null;
        const key = this.#mountedKeys[this.#mountedRows.findIndex((candidate) => candidate.contains(active))];
        if (key === undefined) return null;
        const index = this.#items.findIndex((item) => this.#options.resolveKey(item) === key);
        return index === -1 ? null : index;
    }

    #resolveDesiredRange(overscan: number): WindowedRowRange {
        const { scroller } = this.#options;
        const lastIndex = this.#items.length - 1;
        if (scroller.clientHeight <= 0) return { first: 0, last: Math.min(lastIndex, HIDDEN_SCROLLER_ROW_COUNT - 1) };
        const viewportStart = scroller.scrollTop - this.#readBodyOffset();
        const start = viewportStart - overscan;
        const end = viewportStart + scroller.clientHeight + overscan;
        let first = 0;
        let last = lastIndex;
        let offset = 0;
        for (let index = 0; index <= lastIndex; index += 1) {
            const item = this.#items[index];
            if (item === undefined) continue;
            const next = offset + this.#heights.read(item);
            if (next <= start) first = index + 1;
            if (offset >= end) {
                last = index - 1;
                break;
            }
            offset = next;
        }
        return { first: Math.min(first, lastIndex), last: Math.max(Math.min(first, lastIndex), last) };
    }

    #coversDesiredRange(): boolean {
        const overscan = Math.max(this.#options.scroller.clientHeight, MINIMUM_OVERSCAN_PX);
        const required = this.#resolveDesiredRange(overscan / 2);
        return !this.#stale && this.#range !== null && required.first >= this.#range.first && required.last <= this.#range.last;
    }

    #captureAnchor(retainedKeys: ReadonlySet<string> | null = null): WindowedRowAnchor | null {
        const { scroller } = this.#options;
        if (this.#anchorSuspended || scroller.scrollTop <= 0 || this.#mountedRows.length === 0) return null;
        const scrollerTop = measureLayoutBox(scroller).top + scroller.clientTop;
        const scrollerBottom = scrollerTop + scroller.clientHeight;
        for (const [index, row] of this.#mountedRows.entries()) {
            const key = this.#mountedKeys[index];
            if (!row.isConnected || (retainedKeys !== null && (key === undefined || !retainedKeys.has(key)))) continue;
            const box = measureLayoutBox(row);
            if (box.top >= scrollerBottom) break;
            if (box.bottom > scrollerTop) return { row, top: box.top };
        }
        return null;
    }

    #restoreAnchor(anchor: WindowedRowAnchor | null): void {
        if (anchor === null || !anchor.row.isConnected) return;
        const delta = measureLayoutBox(anchor.row).top - anchor.top;
        if (Math.abs(delta) > SCROLL_ANCHOR_THRESHOLD_PX) this.#options.scroller.scrollTop += delta;
    }

    #patchChildren(range: WindowedRowRange, isViewportRender: boolean): void {
        const { tbody } = this.#options;
        const rows: HTMLTableRowElement[] = [];
        const keys: string[] = [];
        const realized: HTMLTableRowElement[] = [];
        for (let index = range.first; index <= range.last; index += 1) {
            const item = this.#items[index];
            if (item === undefined || this.#renderRow === null) continue;
            const row = this.#renderRow(item, index);
            const rowIndex = String(index + 2);
            if (row.getAttribute('aria-rowindex') !== rowIndex) row.setAttribute('aria-rowindex', rowIndex);
            const key = this.#options.resolveKey(item);
            if (!row.isConnected && (this.#knownKeys.has(key) || isViewportRender)) realized.push(row);
            rows.push(row);
            keys.push(key);
        }
        for (const row of realized) row.setAttribute(PRESENCE_SUSPENDED_ATTRIBUTE, 'true');
        const children = [...(range.first > 0 ? [this.#leadingSpacer] : []), ...rows, ...(range.last < this.#items.length - 1 ? [this.#trailingSpacer] : [])];
        const wanted = new Set<Element>(children);
        for (const child of [...tbody.children]) {
            if (!wanted.has(child)) child.remove();
        }
        children.forEach((child, index) => {
            if (tbody.children[index] !== child) tbody.insertBefore(child, tbody.children[index] ?? null);
        });
        this.#releaseRealizedRowPresence(realized);
        this.#mountedRows = rows;
        this.#mountedKeys = keys;
        this.#range = range;
        this.#stale = false;
    }

    #measureMountedRows(range: WindowedRowRange): void {
        this.#mountedRows.forEach((row, offset) => {
            const item = this.#items[range.first + offset];
            if (item !== undefined) this.#heights.record(item, measureLayoutBox(row).height);
        });
        this.#heights.commit();
    }

    #sampleUnmeasuredGroups(): void {
        if (this.#renderRow === null || this.#range === null || this.#options.scroller.clientHeight <= 0) return;
        const renderRow = this.#renderRow;
        const samples = this.#heights.resolveUnmeasuredGroupIndexes(this.#items).flatMap((index) => {
            const item = this.#items[index];
            return item === undefined ? [] : [{ item, row: renderRow(item, index) }];
        });
        const detached = samples.filter(({ row }) => !row.isConnected);
        if (detached.length === 0) return;
        const anchor = this.#captureAnchor();
        for (const { row } of detached) {
            row.setAttribute(PRESENCE_SUSPENDED_ATTRIBUTE, 'true');
            this.#options.tbody.appendChild(row);
        }
        for (const { item, row } of detached) this.#heights.record(item, measureLayoutBox(row).height);
        for (const { row } of detached) row.remove();
        this.#releaseRealizedRowPresence(detached.map(({ row }) => row));
        this.#measureMountedRows(this.#range);
        this.#syncSpacers(this.#range);
        this.#restoreAnchor(anchor);
    }

    #syncSpacers(range: WindowedRowRange): void {
        let leading = 0;
        let trailing = 0;
        this.#items.forEach((item, index) => {
            if (index < range.first) leading += this.#heights.read(item);
            else if (index > range.last) trailing += this.#heights.read(item);
        });
        syncSpacerHeight(this.#leadingSpacer, leading);
        syncSpacerHeight(this.#trailingSpacer, trailing);
    }

    #render(isViewportRender = false, retainedKeys: ReadonlySet<string> | null = null): void {
        if (this.#items.length === 0) return;
        if (this.#coversDesiredRange()) return;
        const anchor = this.#captureAnchor(retainedKeys);
        const overscan = Math.max(this.#options.scroller.clientHeight, MINIMUM_OVERSCAN_PX);
        const desired = this.#resolveDesiredRange(overscan);
        const focused = this.#resolveFocusedIndex();
        const range = focused === null ? desired : { first: Math.min(desired.first, focused), last: Math.max(desired.last, focused) };
        this.#patchChildren(range, isViewportRender);
        this.#syncSpacers(range);
        this.#measureMountedRows(range);
        this.#syncSpacers(range);
        this.#restoreAnchor(anchor);
        this.#anchorSuspended = false;
    }
}

export { WindowedTableRows };
export type { WindowedRowRenderer, WindowedTableRowsOptions };
