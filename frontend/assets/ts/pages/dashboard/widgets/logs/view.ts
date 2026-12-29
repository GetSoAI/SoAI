/* SoAI - Dashboard page logs rendering [frontend/assets/ts/pages/dashboard/widgets/logs/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureScrollEdges } from '@core/dom/scrollGeometry.ts';
import { SCROLL_END_POSITION, scrollElementTo } from '@core/scroll.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import type { DomPropertyValue } from '@core/dom/propertyValues.ts';
import { requireDocument } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import type { LogEntry } from '@core/logvalidation/types.ts';
import { bindLogSelectionCopy, LogStreamView, renderLogEntryRow } from '@features/logging/public.ts';
import type { NotificationType } from '@core/ui/notifications/types.ts';

interface DashboardLogsViewHost {
    replaceElementContent: (target: Element, content: string | DocumentFragment | HTMLElement, options?: { escape?: boolean }) => void;
    flushDOMUpdates(): void;
    optionalHTMLElement(selector: string, context?: Element | null): HTMLElement | null;
    updateProperty(element: Element, property: string, value: DomPropertyValue): void;
    updateStyle(element: Element, property: string, value: string): void;
    showNotification(message: string, type: NotificationType): void;
}

interface DashboardLogsStreamViewDependencies {
    validateEntry(entry: JsonValue | LogEntry | null | undefined): entry is LogEntry;
    getLineLimit(): number;
}

class DashboardLogsView {
    readonly #host: DashboardLogsViewHost;
    #scrollNode: HTMLElement | null = null;
    #outputNode: HTMLElement | null = null;
    #copyAbortController: AbortController | null = null;

    constructor(host: DashboardLogsViewHost) {
        this.#host = host;
    }

    mount(content: HTMLElement): void {
        this.#host.updateProperty(content, 'className', 'section-content logs-viewer');
        const doc = requireDocument();
        const logsContent = doc.createElement('div');
        logsContent.className = 'logs-content';
        logsContent.id = 'log-content-area';
        const output = doc.createElement('div');
        output.className = 'logs-output-content';
        logsContent.append(output);
        this.#scrollNode = logsContent;
        this.#outputNode = output;
        content.replaceChildren(logsContent);
        this.#copyAbortController?.abort();
        this.#copyAbortController = new AbortController();
        bindLogSelectionCopy({ root: logsContent, signal: this.#copyAbortController.signal, showNotification: (message, type) => this.#host.showNotification(message, type) });
        this.#host.flushDOMUpdates();
    }

    clearContentNode(): void {
        this.#copyAbortController?.abort();
        this.#copyAbortController = null;
        this.#scrollNode = null;
        this.#outputNode = null;
    }

    getPlaceholderText(status: string): string | null {
        if (status === 'filtered') return i18n.t('logs.logLevel.noMatches');
        if (status === 'error') return i18n.t('logs.errors.streamUnavailable');
        if (status === 'reconnecting') {
            return i18n.t('dashboard.sections.logs.reconnecting');
        }
        if (status === 'connecting') {
            return i18n.t('dashboard.sections.logs.connecting');
        }
        return null;
    }

    renderPlaceholder(text: string): void {
        const output = this.#outputNode;
        if (!output) {
            return;
        }
        const doc = requireDocument();
        const placeholder = doc.createElement('div');
        placeholder.className = 'log-entry';
        placeholder.dataset['level'] = 'INFO';
        placeholder.dataset['placeholder'] = 'true';
        placeholder.textContent = text;
        output.replaceChildren(placeholder);
    }

    hidePlaceholder(): void {
        const output = this.#outputNode;
        if (!output) {
            return;
        }
        const placeholder = this.#host.optionalHTMLElement('[data-placeholder="true"]', output);
        if (placeholder) {
            placeholder.remove();
        }
    }

    createEntryNode(entry: LogEntry, index: number): HTMLDivElement {
        return renderLogEntryRow(entry, index, { level: entry.level, component: entry.component ?? '', timestamp: entry.timestamp });
    }

    applyFontScale(fontScale: number): void {
        const output = this.#outputNode;
        if (output) {
            const following = this.#isAtBottom();
            this.#host.updateStyle(output, 'fontSize', `${fontScale}rem`);
            if (following) {
                this.#host.flushDOMUpdates();
                this.#scrollToEnd();
            }
        }
    }

    #isAtBottom(): boolean {
        const viewport = this.#scrollNode;
        return viewport !== null && measureScrollEdges({ position: viewport.scrollTop, extent: viewport.scrollHeight, viewport: viewport.clientHeight, tolerance: 2 }).atEnd;
    }

    #scrollToEnd(): void {
        const scrollNode = this.#scrollNode;
        if (scrollNode) {
            scrollElementTo(scrollNode, { top: SCROLL_END_POSITION, behavior: 'instant' });
        }
    }

    createLogStreamView(dependencies: DashboardLogsStreamViewDependencies): LogStreamView {
        return new LogStreamView({
            validateEntry: dependencies.validateEntry,
            getLineLimit: dependencies.getLineLimit,
            createEntryNode: (entry, sequence) => this.createEntryNode(entry, sequence),
            getOutputNode: () => this.#outputNode,
            getScrollViewport: () => this.#scrollNode,
            replaceContent: (target, fragment) => this.#host.replaceElementContent(target, fragment, { escape: false }),
            showPlaceholder: (text) => this.renderPlaceholder(text),
            hidePlaceholder: () => this.hidePlaceholder(),
            autoScroll: () => this.#isAtBottom(),
            scrollToEnd: () => this.#scrollToEnd(),
            getPlaceholderText: (status) => this.getPlaceholderText(status)
        });
    }
}

export { DashboardLogsView };
