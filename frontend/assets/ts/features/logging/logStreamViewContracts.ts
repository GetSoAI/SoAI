/* SoAI - Log stream rendering configuration [frontend/assets/ts/features/logging/logStreamViewContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LogEntry } from '@core/logvalidation/types.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

interface LogStreamConfig {
    getPlaceholderText(status: string): string | null;
    showPlaceholder(text: string): void;
    hidePlaceholder(): void;
    validateEntry(entry: JsonValue | LogEntry | null | undefined): entry is LogEntry;
    isEntryVisible?(entry: LogEntry): boolean;
    isDuplicate?(lastEntry: LogEntry | null, nextEntry: LogEntry): boolean;
    getOutputNode(): Element | null;
    getScrollViewport(): HTMLElement | null;
    createEntryNode(entry: LogEntry, sequence: number): Node;
    replaceContent(output: Element, fragment: DocumentFragment): void;
    autoScroll(): boolean;
    scrollToEnd(): void;
    getLineLimit(): number;
    removeChild?(node: Node): void;
    newestFirst?: boolean | undefined;
    reconcileRows?: ((rows: readonly HTMLElement[]) => void) | undefined;
}

export type { LogStreamConfig };
