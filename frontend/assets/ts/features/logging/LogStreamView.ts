/* SoAI - Logging feature log stream view [frontend/assets/ts/features/logging/LogStreamView.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { cancelReorderMotion, captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { dom } from '@core/dom/dom.ts';
import type { LogEntry } from '@core/logvalidation/types.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { isArray, isObject, isString } from '@core/typeGuards.ts';
import { arraysEqual, deepEqual } from '@core/primitives/equality.ts';
import { commitLogRows } from '@features/logging/logRowReconciliation.ts';
import type { LogStreamConfig } from '@features/logging/logStreamViewContracts.ts';
import { LogStreamMotion } from '@features/logging/logStreamMotion.ts';

interface TrackedEntry {
    key: string;
    entry: LogEntry;
    sequence: number;
}

class LogStreamView {
    config: LogStreamConfig;
    entries: TrackedEntry[] = [];
    sequence: number = 0;
    historyPending: boolean = false;
    #renderQueue: AnimationFrameRenderQueue<boolean>;
    #destroyed: boolean = false;
    readonly #motion = new LogStreamMotion();
    #revision = 0;
    #renderedRevision = -1;
    #renderedOutput: Element | null = null;
    #renderedSequences: string[] = [];
    readonly #nodes = new Map<string, HTMLElement>();
    readonly #clearWatermarks = new Map<string, number>();
    readonly #observedWatermarks = new Map<string, number>();
    #authoritativeHistory = false;
    #transitionPending = false;
    #historyChanged = false;
    #renderedPlaceholder: string | null = null;

    constructor(config: LogStreamConfig) {
        this.config = config;
        this.#renderQueue = new AnimationFrameRenderQueue({
            label: 'LogStreamView',
            render: () => this.#renderBuffer(),
            merge: () => true,
            isDisposed: () => this.#destroyed
        });
    }

    handleStreamEvent(event: JsonValue | null | undefined): void {
        if (!event || !isObject(event)) return;
        const typeValue = event['type'];
        if (!isString(typeValue)) return;
        if (typeValue === 'policy') {
            const handlerId = event['handlerId'];
            const watermark = event['watermark'];
            if (typeof handlerId === 'string' && typeof watermark === 'number') {
                if (!this.#observedWatermarks.has(handlerId)) {
                    this.#observedWatermarks.clear();
                    this.#clearWatermarks.clear();
                }
                this.#observedWatermarks.set(handlerId, Math.max(this.#observedWatermarks.get(handlerId) ?? 0, watermark));
            }
            return;
        }
        if (typeValue === 'connection') {
            const statusValue = event['status'];
            const status = isString(statusValue) ? statusValue : 'connecting';
            this.handleConnection(status);
            return;
        }
        if (typeValue === 'snapshot') {
            this.historyPending = false;
            this.queueRender();
            return;
        }
        if (typeValue === 'history') {
            const entriesValue = event['entries'];
            if (!isArray(entriesValue)) {
                return;
            }
            this.replaceHistory(entriesValue);
            return;
        }
        if (typeValue === 'log') {
            const modeValue = event['mode'];
            const mode = isString(modeValue) ? modeValue : null;
            const buffered = mode === 'replay' || mode === 'history';
            if (buffered) {
                this.#historyChanged = true;
                this.historyPending = true;
                if (this.appendEntry(event['entry'])) {
                    this.queueRender();
                }
                return;
            }
            if (this.historyPending) {
                this.historyPending = false;
                this.queueRender();
            }
            if (this.appendEntry(event['entry'])) {
                const appended = this.entries[this.entries.length - 1];
                if (appended && (this.config.isEntryVisible?.(appended.entry) ?? true)) this.#motion.recordEntry();
                this.queueRender();
            }
        }
    }

    handleConnection(status: string): void {
        if (this.entries.length) {
            return;
        }
        const placeholder = this.config.getPlaceholderText(status);
        if (placeholder) {
            this.config.showPlaceholder(placeholder);
        }
    }

    appendEntry(entry: JsonValue | LogEntry | null | undefined): boolean {
        if (!this.config.validateEntry(entry)) {
            return false;
        }
        const validatedEntry: LogEntry = entry;
        if (validatedEntry.handlerId && validatedEntry.sequence !== undefined) {
            this.#observedWatermarks.set(validatedEntry.handlerId, Math.max(this.#observedWatermarks.get(validatedEntry.handlerId) ?? 0, validatedEntry.sequence));
            if (validatedEntry.sequence <= (this.#clearWatermarks.get(validatedEntry.handlerId) ?? 0)) return false;
        }
        if (validatedEntry.recordId && this.entries.some((tracked) => tracked.key === validatedEntry.recordId)) return false;
        const last = this.entries[this.entries.length - 1];
        if (this.isDuplicate(last, validatedEntry)) {
            return false;
        }
        const sequence = this.sequence++;
        const trackedEntry: TrackedEntry = { entry: validatedEntry, sequence, key: validatedEntry.recordId ?? `legacy:${sequence}` };
        this.entries.push(trackedEntry);
        this.#revision += 1;
        this.trimEntries();
        return true;
    }

    replaceHistory(entries: ReadonlyArray<JsonValue | LogEntry | null | undefined>): void {
        const validated = entries.map((entry) => {
            if (!this.config.validateEntry(entry)) throw new Error('History contains an invalid log entry');
            return entry;
        });
        const previous = new Map(this.entries.map((tracked) => [tracked.key, tracked]));
        const used = new Set<string>();
        const prepared: TrackedEntry[] = [];
        for (const entry of validated) {
            if (entry.handlerId && entry.sequence !== undefined) {
                this.#observedWatermarks.set(entry.handlerId, Math.max(this.#observedWatermarks.get(entry.handlerId) ?? 0, entry.sequence));
                if (entry.sequence <= (this.#clearWatermarks.get(entry.handlerId) ?? 0)) continue;
            }
            const existing = entry.recordId ? previous.get(entry.recordId) : this.entries.find((tracked) => !used.has(tracked.key) && deepEqual(tracked.entry, entry));
            const sequence = existing?.sequence ?? this.sequence++;
            const key = entry.recordId ?? existing?.key ?? `legacy:${sequence}`;
            if (used.has(key)) continue;
            used.add(key);
            prepared.push(existing ?? { entry, sequence, key });
        }
        this.#historyChanged = true;
        this.entries = prepared;
        this.trimEntries();
        this.#authoritativeHistory = true;
        this.historyPending = false;
        this.#revision += 1;
        this.queueRender();
    }

    isDuplicate(lastEntry: TrackedEntry | undefined, nextEntry: LogEntry): boolean {
        if (nextEntry.recordId) return lastEntry?.entry.recordId === nextEntry.recordId;
        if (typeof this.config.isDuplicate === 'function') {
            return this.config.isDuplicate(lastEntry?.entry ?? null, nextEntry);
        }
        return lastEntry !== undefined && deepEqual(lastEntry.entry, nextEntry, { nullishEqual: false });
    }

    removeChild(node: Node): void {
        if (this.config.removeChild) {
            this.config.removeChild(node);
            return;
        }
        node.parentNode?.removeChild(node);
    }

    trimEntries(): void {
        if (!Array.isArray(this.entries)) {
            this.reset();
            return;
        }
        const limit = this.config.getLineLimit();
        if (!Number.isFinite(limit) || limit <= 0) {
            this.reset();
            return;
        }
        if (this.entries.length <= limit) {
            return;
        }
        const overflow = this.entries.length - limit;
        this.entries.splice(0, overflow);
        this.#revision += 1;
    }

    queueRender(): void {
        this.#renderQueue.schedule(true);
    }

    renderBuffer(): void {
        this.#renderBuffer();
    }

    refreshVisibility(): void {
        this.#historyChanged = true;
        this.#revision += 1;
        this.queueRender();
    }

    #renderBuffer(): void {
        if (this.#destroyed) return;
        const output = this.config.getOutputNode();
        if (!output) return;
        if (this.#renderedOutput !== output) {
            this.#renderedOutput = output;
            this.#renderedRevision = -1;
            this.#renderedSequences = [];
        }
        if (this.#renderedRevision === this.#revision) return;
        const isEntryVisible = this.config.isEntryVisible;
        const matchingEntries = isEntryVisible ? this.entries.filter((tracked) => isEntryVisible(tracked.entry)) : this.entries;
        const visibleEntries = this.config.newestFirst === true ? [...matchingEntries].reverse() : matchingEntries;
        const sequences = visibleEntries.map((tracked) => tracked.key);
        if (!visibleEntries.length) {
            if (this.#renderedSequences.length || this.#renderedRevision < 0) this.#motion.reset();
            this.#historyChanged = false;
            this.#transitionPending = false;
            if (this.#renderedSequences.length || this.#renderedRevision < 0) this.config.replaceContent(output, dom.createFragment());
            this.#renderedRevision = this.#revision;
            this.#renderedSequences = [];
            this.#nodes.clear();
            const placeholder = this.config.getPlaceholderText(this.entries.length || this.#authoritativeHistory ? 'filtered' : 'connecting');
            if (placeholder && placeholder !== this.#renderedPlaceholder) this.config.showPlaceholder(placeholder);
            this.#renderedPlaceholder = placeholder;
            return;
        }
        if (this.#renderedRevision >= 0 && arraysEqual(this.#renderedSequences, sequences)) {
            this.#renderedRevision = this.#revision;
            this.#historyChanged = false;
            this.#transitionPending = false;
            return;
        }
        if (this.#historyChanged) {
            this.#motion.suppress();
            this.#historyChanged = false;
        }
        if (!(output instanceof HTMLElement)) throw new Error('Log output requires an HTMLElement');
        const desired = visibleEntries.map((tracked) => {
            const existing = this.#nodes.get(tracked.key);
            if (existing) return existing;
            const created = this.config.createEntryNode(tracked.entry, tracked.entry.sequence ?? tracked.sequence);
            if (!(created instanceof HTMLElement)) throw new Error('Log row requires an HTMLElement');
            created.dataset['collectionId'] = tracked.key;
            return created;
        });
        this.config.reconcileRows?.(desired);
        const following = this.config.autoScroll();
        const reorder = this.#transitionPending ? captureReorderMotion(output, (element) => element.dataset['collectionId'] ?? null) : null;
        this.#transitionPending = false;
        const playMotion = this.#motion.prepare(output, following, this.config.getScrollViewport(), this.config.newestFirst === true);
        this.config.hidePlaceholder();
        this.#renderedPlaceholder = null;
        commitLogRows({ output, desired, previousKeys: this.#renderedSequences, following, remove: (node) => this.removeChild(node), replace: (target, fragment) => this.config.replaceContent(target, fragment) });
        this.#nodes.clear();
        desired.forEach((node, index) => {
            const key = sequences[index];
            if (key !== undefined) this.#nodes.set(key, node);
        });
        this.#renderedSequences = sequences;
        this.#renderedRevision = this.#revision;
        if (following) this.config.scrollToEnd();
        reorder?.play();
        playMotion?.();
    }

    prepareTransition(): void {
        this.#transitionPending = true;
    }

    withdraw(): void {
        this.#renderQueue.cancel();
        this.#motion.reset();
        const output = this.config.getOutputNode();
        if (output instanceof HTMLElement) cancelReorderMotion(output);
    }

    clear(): void {
        this.withdraw();
        for (const [handlerId, watermark] of this.#observedWatermarks) this.#clearWatermarks.set(handlerId, watermark);
        this.reset();
    }

    applyLineLimit(): void {
        this.trimEntries();
        this.#renderBuffer();
    }

    reset(): void {
        this.entries = [];
        this.sequence = 0;
        this.#motion.reset();
        this.#revision += 1;
        this.#renderedOutput = null;
        this.#renderedSequences = [];
        this.#nodes.clear();
    }

    showPlaceholder(text: string): void {
        if (text) {
            this.config.showPlaceholder(text);
        }
    }

    destroy(): void {
        this.#destroyed = true;
        this.#renderQueue.dispose();
        this.reset();
    }

    getEntryCount(): number {
        return this.entries.length;
    }
}

export { LogStreamView };
export type { TrackedEntry };
