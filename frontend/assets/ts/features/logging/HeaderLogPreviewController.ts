/* SoAI - Visibility-owned header log preview [frontend/assets/ts/features/logging/HeaderLogPreviewController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { formatUtcLogTime, formatUtcLogTimestamp } from '@core/localization/public.ts';
import { dom } from '@core/dom/dom.ts';
import { syncStableCheckerboardClasses } from '@core/dom/checkerboardAssignment.ts';
import { measureScrollEdges } from '@core/dom/scrollGeometry.ts';
import { i18n } from '@core/i18n/index.ts';
import { requireHeaderDropdownElement, requireHeaderDropdownButton } from '@core/layout/header/dropdownElements.ts';
import { openHeaderLogsWindow } from '@core/layout/header/logsWindow.ts';
import { observePresentedElement, type PresentedElementObserver } from '@core/lifecycle/presentedElement.ts';
import type { HeaderLogPreview } from '@core/logging/protocols.ts';
import { getLogValidation } from '@core/logvalidation/public.ts';
import type { LogEntry } from '@core/logvalidation/types.ts';
import { scrollElementTo } from '@core/scroll.ts';
import { DROPDOWN_CHEVRON_OPTIONS } from '@core/ui/dropdown/chevron.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';
import { toggleHidden } from '@core/ui/visibility.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { LogStreamView } from '@features/logging/LogStreamView.ts';
import { normalizeLogMessage } from '@features/logging/logMessage.ts';
import { CORE_LOG_SOURCE } from '@features/logging/logstreamservice/constants.ts';
import type { LogStream } from '@features/logging/logstreamservice/service.ts';

class HeaderLogPreviewController implements HeaderLogPreview {
    readonly #stream;
    readonly #hide;
    #controller: AbortController | null = null;
    #observer: PresentedElementObserver | null = null;
    #view: LogStreamView | null = null;
    #output: HTMLElement | null = null;
    #unsubscribe: (() => void) | null = null;
    #menuOpen = false;
    #expanded = false;
    #following = true;
    #generation = 0;
    #statusQueue: AnimationFrameRenderQueue<string> | null = null;

    constructor(stream: Pick<LogStream, 'subscribe'>, hide: () => void) {
        this.#stream = stream;
        this.#hide = hide;
    }

    initialize(): void {
        this.destroy();
        const controller = new AbortController();
        this.#controller = controller;
        const manager = requireHeaderDropdownElement('#header-log-manager', 'header logs');
        manager.classList.remove('header-notification-manager--expanded');
        const header = requireHeaderDropdownElement('.header-notification-center-header', 'logs section header', manager);
        const toggle = requireHeaderDropdownButton('#header-log-toggle', 'logs toggle');
        toggle.setAttribute('aria-expanded', 'false');
        const panel = requireHeaderDropdownElement('#header-log-panel', 'logs panel');
        panel.inert = true;
        panel.setAttribute('aria-hidden', 'true');
        const output = requireHeaderDropdownElement('#header-log-output', 'logs output');
        this.#output = output;
        output.setAttribute('role', 'list');
        const viewport = requireHeaderDropdownElement('#header-log-scroll', 'logs viewport');
        const status = requireHeaderDropdownElement('#header-log-status', 'logs status');
        status.textContent = i18n.t('logs.connecting');
        const statusQueue = new AnimationFrameRenderQueue<string>({
            label: 'HeaderLogsStatus',
            render: (message) => {
                status.textContent = message;
            },
            merge: (_previous, next) => next,
            isDisposed: () => this.#controller !== controller
        });
        this.#statusQueue = statusQueue;
        const open = requireHeaderDropdownButton('#header-log-open', 'open logs');
        toggleHidden(open, true);
        const view = new LogStreamView({
            validateEntry: (entry): entry is LogEntry => getLogValidation().validateLogEntry(entry).valid,
            getLineLimit: () => 100,
            getOutputNode: () => output,
            getScrollViewport: () => viewport,
            createEntryNode: (entry) => this.#createRow(output.ownerDocument, entry),
            reconcileRows: syncStableCheckerboardClasses,
            newestFirst: true,
            replaceContent: (target, fragment) => target.replaceChildren(fragment),
            autoScroll: () => this.#following,
            scrollToEnd: () => scrollElementTo(viewport, { top: 0, behavior: 'instant' }),
            getPlaceholderText: () => null,
            showPlaceholder: (text) => {
                status.textContent = text;
            },
            hidePlaceholder: () => undefined
        });
        this.#view = view;
        this.#observer = observePresentedElement(
            toggle,
            null,
            (presented) => {
                if (!presented) {
                    this.#withdraw();
                    return;
                }
                const generation = ++this.#generation;
                statusQueue.schedule(i18n.t('logs.connecting'));
                this.#unsubscribe = this.#stream.subscribe(
                    (event) => {
                        if (generation !== this.#generation || !this.#menuOpen || !this.#expanded) return;
                        if (event.type === 'connection' && event.status !== 'connected') {
                            statusQueue.schedule(event.code === 'forbidden_error' ? i18n.t('logs.errors.streamForbidden') : event.status === 'error' ? i18n.t('logs.errors.streamUnavailable') : event.status === 'connecting' ? i18n.t('logs.connecting') : i18n.t('logs.reconnecting'));
                        }
                        if (event.type === 'snapshot' || event.type === 'history' || event.type === 'log') statusQueue.schedule('');
                        view.handleStreamEvent({ ...event });
                    },
                    { source: CORE_LOG_SOURCE, replayLimit: 100, minimumLevel: null }
                );
            },
            false
        );
        header.addEventListener(
            'click',
            () => {
                this.#expanded = !this.#expanded;
                if (this.#expanded) this.#following = true;
                manager.classList.toggle('header-notification-manager--expanded', this.#expanded);
                toggle.setAttribute('aria-expanded', String(this.#expanded));
                panel.setAttribute('aria-hidden', String(!this.#expanded));
                panel.inert = !this.#expanded;
                toggleHidden(open, !this.#expanded);
                this.#observer?.setEnabled(this.#menuOpen && this.#expanded);
            },
            { signal: controller.signal }
        );
        viewport.addEventListener(
            'scroll',
            () => {
                this.#following = measureScrollEdges({ position: viewport.scrollTop, extent: viewport.scrollHeight, viewport: viewport.clientHeight, tolerance: 2 }).atStart;
            },
            { signal: controller.signal, passive: true }
        );
        open.addEventListener(
            'click',
            (event) => {
                event.stopPropagation();
                this.#hide();
                try {
                    openHeaderLogsWindow();
                } catch (error) {
                    showOperationFailureNotification({
                        error: ensureError(error),
                        fallbackMessage: i18n.t('common.errors.operationFailed'),
                        showNotification: (message, type) => {
                            showNotification(message, type);
                        },
                        onUnhandledError: (failure) => errorHandler.warn('HeaderLogs', 'Unable to open Logs window', failure)
                    });
                }
            },
            { signal: controller.signal }
        );
        this.localize();
    }

    setMenuOpen(open: boolean): void {
        if (open && !this.#menuOpen) this.#following = true;
        this.#menuOpen = open;
        this.#observer?.setEnabled(open && this.#expanded);
    }

    localize(): void {
        if (!this.#controller) return;
        const title = requireHeaderDropdownElement('#header-log-title', 'logs title');
        title.textContent = i18n.t('header.menu.logs');
        this.#output?.setAttribute('aria-label', i18n.t('header.menu.logs'));
        const open = requireHeaderDropdownButton('#header-log-open', 'open logs');
        open.setAttribute('aria-label', i18n.t('header.notificationCenter.actions.openLogs'));
        setTooltipText(open, i18n.t('header.notificationCenter.actions.openLogs'));
        dom.setHTML(open, getIconSync('window', { size: 12 }), { escape: false });
        const toggle = requireHeaderDropdownButton('#header-log-toggle', 'logs toggle');
        toggle.setAttribute('aria-label', i18n.t('header.menu.logs'));
        const chevron = requireHeaderDropdownElement('.ui-raised-header__chevron', 'logs chevron', toggle);
        dom.setHTML(chevron, getIconSync('chevron-down', DROPDOWN_CHEVRON_OPTIONS), { escape: false });
    }

    #createRow(document: Document, entry: LogEntry): HTMLElement {
        const row = document.createElement('div');
        row.className = 'header-log-row dropdown-item';
        row.setAttribute('role', 'listitem');
        row.dataset['level'] = entry.level;
        const timestampLabel = formatUtcLogTimestamp(entry.timestamp);
        row.setAttribute('aria-label', `${timestampLabel} ${entry.level} ${normalizeLogMessage(entry)}`);
        const time = document.createElement('span');
        time.className = 'header-log-row__time';
        time.dir = 'ltr';
        time.textContent = formatUtcLogTime(entry.timestamp);
        setTooltipText(time, timestampLabel);
        const message = document.createElement('span');
        message.className = 'header-log-row__message u-line-clamp-2';
        message.dir = 'auto';
        message.textContent = normalizeLogMessage(entry);
        setTooltipText(message, message.textContent);
        row.append(time, message);
        return row;
    }

    #withdraw(): void {
        this.#generation += 1;
        const unsubscribe = this.#unsubscribe;
        this.#unsubscribe = null;
        unsubscribe?.();
        this.#view?.withdraw();
        this.#statusQueue?.cancel();
    }

    destroy(): void {
        this.#menuOpen = false;
        this.#expanded = false;
        this.#observer?.dispose();
        this.#observer = null;
        this.#withdraw();
        this.#view?.destroy();
        this.#view = null;
        this.#output?.replaceChildren();
        this.#output = null;
        this.#statusQueue?.dispose();
        this.#statusQueue = null;
        this.#controller?.abort();
        this.#controller = null;
    }
}

export { HeaderLogPreviewController };
