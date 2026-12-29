/* SoAI - Logs output view, validation, placeholder, scrolling, and line-limit ownership [frontend/assets/ts/pages/logs/controllers/page/LogsViewSession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { LogEntry } from '@core/logvalidation/types.ts';
import { getLogValidation } from '@core/logvalidation/public.ts';
import { LOG_LEVEL_FILTERS, meetsMinimumLogLevel, type LogLevelFilter, type LogLevel } from '@core/logvalidation/severity.ts';
import type { PageDom } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { StorageService } from '@core/storage/StorageService.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { LogStreamView } from '@features/logging/public.ts';
import { DEFAULT_LOG_LINE_LIMIT, getLogLevelLabel } from '@pages/logs/contracts/constants.ts';
import { clearLogsPage } from '@pages/logs/controllers/page/logsPageClearController.ts';
import { hideLogsPlaceholder, resolveLogsPlaceholderText, showLogsPlaceholder } from '@pages/logs/controllers/page/logsPagePlaceholderController.ts';
import { isLogsAtBottom, scrollLogsToBottom } from '@pages/logs/controllers/page/logsPageScrollController.ts';
import { requireLogsUi } from '@pages/logs/dom.ts';
import { buildLogEntryNode } from '@pages/logs/mappers/mappers.ts';
import { createLogsLogViewForStandardPage } from '@pages/logs/services/logview/service.ts';
import type { LogsUiRefs, StreamPayload } from '@pages/logs/types.ts';

const LOGS_BOTTOM_LOCK_THRESHOLD_PX = 2;

class LogsViewSession {
    autoScroll = true;
    lineLimit = DEFAULT_LOG_LINE_LIMIT;
    minimumLevel: LogLevelFilter = 'DEFAULT';
    #renderLineLimit = DEFAULT_LOG_LINE_LIMIT;
    #backendLevel: LogLevel = 'TRACE';
    #coreSourceSelected = true;
    readonly #pageDom: PageDom;
    readonly #storage: StorageService;
    readonly #document: Document;
    readonly #view: LogStreamView;
    #ui: LogsUiRefs | null = null;

    constructor(dependencies: { document: Document; pageDom: PageDom; storage: StorageService }) {
        this.#document = dependencies.document;
        this.#pageDom = dependencies.pageDom;
        this.#storage = dependencies.storage;
        this.#view = createLogsLogViewForStandardPage({
            replaceElementContent: (target, html, options) => this.#pageDom.replaceContent(target, html, options),
            autoScroll: () => this.autoScroll,
            scrollToBottom: () => this.#scrollToBottom(),
            getLogLineLimit: () => this.#renderLineLimit,
            isEntryVisible: () => true,
            validateEntry: (entry): entry is LogEntry => this.#validateEntry(entry),
            getOutputNode: () => this.output,
            getScrollViewport: () => this.#ui?.root ?? null,
            createEntryNode: buildLogEntryNode,
            updatePlaceholder: (text) => this.#updatePlaceholder(text),
            hidePlaceholder: () => this.#hidePlaceholder(),
            getPlaceholderText: (status) => resolveLogsPlaceholderText(status)
        });
    }

    get ui(): LogsUiRefs {
        if (this.#ui) return this.#ui;
        this.#ui = requireLogsUi({
            requireHTMLElement: (selector, context) => this.#pageDom.requireHTMLElement(selector, context),
            optionalHTMLElement: (selector, context) => this.#pageDom.optionalHTMLElement(selector, context)
        });
        return this.#ui;
    }

    get output(): Element | null {
        return this.#ui?.output ?? null;
    }

    initialize(): void {
        void this.ui;
    }

    handlePayload(payload: StreamPayload): void {
        this.#view.handleStreamEvent({ ...payload });
    }

    renderBuffer(): void {
        this.#view.renderBuffer();
    }

    showFailure(message: string): void {
        if (this.#view.getEntryCount() === 0) this.#view.showPlaceholder(message);
    }

    readonly handleScroll = (): void => {
        this.autoScroll = isLogsAtBottom(this.ui.root, LOGS_BOTTOM_LOCK_THRESHOLD_PX);
    };

    clear(): void {
        clearLogsPage({
            doc: this.#document,
            ui: this.ui,
            output: this.output,
            logView: this.#view,
            replaceElementContent: (target, html, options) => this.#pageDom.replaceContent(target, html, options)
        });
    }

    updateLineLimit(limit: number): boolean {
        const validation = getLogValidation().validateLogLineLimit(limit);
        if (!validation.valid || validation.limit === null) return false;
        this.lineLimit = validation.limit;
        this.#storage.setLogLineLimit?.(validation.limit);

        return true;
    }

    updateMinimumLevel(level: string): void {
        const selectedLevel = LOG_LEVEL_FILTERS.find((candidate) => candidate === level);
        if (!selectedLevel) throw new Error('Log level filter requires a supported level');
        if (!this.#coreSourceSelected || selectedLevel === this.minimumLevel) return;
        this.minimumLevel = selectedLevel;
        this.ui.levelLabel.textContent = getLogLevelLabel(selectedLevel);
    }

    updateSource(source: string): void {
        const coreSelected = source === 'core';
        this.ui.sourceLabel.textContent = coreSelected ? i18n.t('logs.logSource.options.core') : source;
        this.ui.levelControl.classList.toggle('u-hidden', !coreSelected);
        this.ui.levelSelect.disabled = !coreSelected;
        if (coreSelected === this.#coreSourceSelected) return;
        this.#coreSourceSelected = coreSelected;
    }

    commitLineLimit(limit: number): void {
        this.#renderLineLimit = limit;
        this.#view.prepareTransition();
    }

    withdraw(): void {
        this.#view.withdraw();
    }

    updateBackendLevel(level: LogLevel): boolean {
        this.#backendLevel = level;
        const explanation = i18n.t('logs.logLevel.unavailable', { level: getLogLevelLabel(level) });
        this.ui.levelSelect.title = explanation;
        this.ui.levelSelect.setAttribute('aria-description', explanation);
        for (const option of this.ui.levelSelect.options) {
            const canonical = LOG_LEVEL_FILTERS.find((candidate) => candidate === option.value);
            option.disabled = canonical !== undefined && canonical !== 'DEFAULT' && !meetsMinimumLogLevel(canonical, level);
            option.title = option.disabled ? explanation : '';
        }
        if (this.minimumLevel !== 'DEFAULT' && !meetsMinimumLogLevel(this.minimumLevel, this.#backendLevel)) {
            this.minimumLevel = 'DEFAULT';
            this.ui.levelSelect.value = 'DEFAULT';
            this.ui.levelLabel.textContent = i18n.t('logs.logLevel.options.DEFAULT');
            return false;
        }
        return true;
    }

    destroy(): void {
        this.#view.destroy();
        this.#ui = null;
    }

    #validateEntry(entry: JsonValue | LogEntry | null | undefined): entry is LogEntry {
        return Boolean(entry) && getLogValidation().validateLogEntry(entry).valid;
    }

    #updatePlaceholder(text: string): void {
        showLogsPlaceholder(this.ui, text);
    }

    #hidePlaceholder(): void {
        hideLogsPlaceholder(this.ui);
    }

    #scrollToBottom(): void {
        this.#pageDom.flush();
        scrollLogsToBottom(this.ui.root);
    }
}

export { LogsViewSession };
