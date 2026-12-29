/* SoAI - Logs routed page [frontend/assets/ts/pages/logs/LogsPage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { downloadAuthenticatedResponse } from '@core/api/authenticatedDownload.ts';
import { readApiErrorField } from '@core/apiError.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { resolveOperationCauseMessage } from '@core/errors/operationCausePresentation.ts';
import { isPageTerminating } from '@core/lifecycle/pageTermination.ts';
import { beginLoadingButtonWithClear } from '@core/ui/loadingbuttons/service.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import type { BasePageDependencies } from '@core/routing/pages/pagetypes/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { createHeaderActionController, type HeaderActionController } from '@core/headerActionBus.ts';
import { i18n } from '@core/i18n/index.ts';
import { signalAborted } from '@core/lifecycle/abortSignals.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { StaticBasePage, type RenderContext } from '@core/StaticBasePage.ts';
import { TextZoomController } from '@core/TextZoomController.ts';
import { bindPageActionDispatcher } from '@core/dom/dataActionBinding.ts';
import { isNumber, isString } from '@core/typeGuards.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { observePresentedElement, type PresentedElementObserver } from '@core/lifecycle/presentedElement.ts';
import { LogsStreamTransition } from '@pages/logs/controllers/page/logsStreamTransitionController.ts';
import { bindLogSelectionCopy, CORE_LOG_SOURCE, getLogStreamFailureMessage } from '@features/logging/public.ts';
import { LOGS_ACTION_LINE_LIMIT_CHANGE, LOGS_ACTION_SOURCE_CHANGE, isLogsActionId, type LogsActionId } from '@pages/logs/actions.ts';
import { DEFAULT_TEXT_ZOOM } from '@pages/logs/contracts/constants.ts';
import { dispatchLogsPageDelegatedAction } from '@pages/logs/controllers/page/logsPageDelegatedActionController.ts';
import { LogsViewSession } from '@pages/logs/controllers/page/LogsViewSession.ts';
import { loadAvailableLogSources } from '@pages/logs/services/logsources/service.ts';
import { persistLogsSourcePreference, resolveLogsSourcePreference } from '@pages/logs/services/pagecontrols/service.ts';
import { resolveLogLineLimitFromStorage } from '@pages/logs/services/preferences/service.ts';
import { openHeaderLogsWindow } from '@core/layout/header/logsWindow.ts';
import { VALID_LOG_LINE_LIMITS } from '@core/logvalidation/public.ts';
import type { LogStreamService, StreamPayload } from '@pages/logs/types.ts';
import { renderLogsPageView } from '@pages/logs/view.ts';

export const PAGE_ID = 'logs';
class LogsPage extends StaticBasePage {
    textZoom = DEFAULT_TEXT_ZOOM;
    textZoomController: TextZoomController | null = null;
    logSource = CORE_LOG_SOURCE;
    availableLogSources: readonly string[] = [CORE_LOG_SOURCE];
    #presented = false;
    #visibility: PresentedElementObserver | null = null;
    readonly #transition: LogsStreamTransition;
    readonly #viewSession: LogsViewSession;
    private readonly handleLogStreamPayload = (payload: StreamPayload): void => {
        this.#viewSession.handlePayload(payload);
    };
    #downloadOperation: { button: HTMLButtonElement; signal: AbortSignal; clearLoading: () => void } | null = null;
    #detachActionController: HeaderActionController | null = null;
    constructor(logStream: LogStreamService, basePageDependencies: BasePageDependencies) {
        super(PAGE_ID, { dependencies: basePageDependencies });
        const viewSession = new LogsViewSession({ document: this.dependencies.dom.getDocument(), pageDom: this.pageDom, storage: this.dependencies.storage });
        this.#viewSession = viewSession;
        this.#transition = new LogsStreamTransition({
            stream: logStream,
            commit: (target) => viewSession.commitLineLimit(target.lineLimit),
            handlePayload: this.handleLogStreamPayload,
            acceptPolicy: (policy) => {
                const valid = viewSession.updateBackendLevel(policy.backendLevel);
                if (!valid) terminateHandledPromise(this.startLogsStream());
                return valid;
            },
            setPending: (pending) => viewSession.ui.outputContainer.setAttribute('aria-busy', String(pending)),
            failed: (previous, code, traceId) => {
                if (previous) {
                    this.logSource = previous.source;
                    viewSession.updateSource(previous.source);
                    viewSession.ui.sourceSelect.value = previous.source;
                    if (previous.source === CORE_LOG_SOURCE) viewSession.updateMinimumLevel(previous.minimumLevel ?? 'DEFAULT');
                    viewSession.ui.levelSelect.value = viewSession.minimumLevel;
                    viewSession.updateLineLimit(previous.lineLimit);
                    viewSession.ui.lineLimitSelect.value = String(previous.lineLimit);
                }
                const message = getLogStreamFailureMessage(code, traceId);
                viewSession.showFailure(message);
                this.feedback.show(message, 'error');
            },
            withdraw: () => viewSession.withdraw()
        });
    }
    override getRequiredResources(): string[] {
        return [];
    }
    protected override async afterInitialization(parameters: JsonObject | null, context: { signal?: AbortSignal } = {}): Promise<void> {
        await super.afterInitialization(parameters, context);
        if (signalAborted(context.signal ?? null)) {
            return;
        }
        this.#viewSession.lineLimit = resolveLogLineLimitFromStorage(this.dependencies.storage);
        this.textZoomController = this.textZoomController ?? TextZoomController.createForLogs(this.dependencies.storage);
        this.textZoom = this.textZoomController.initialize({ pageDom: this.pageDom, dom: this.dependencies.dom });
    }
    override async beforeRender(parameters: JsonObject): Promise<JsonObject> {
        await super.beforeRender(parameters);
        const sources = await loadAvailableLogSources(this.dependencies.api);
        this.availableLogSources = [CORE_LOG_SOURCE, ...sources.filter((source) => source !== CORE_LOG_SOURCE)];
        this.logSource = resolveLogsSourcePreference(this.dependencies.storage, this.availableLogSources);
        return {};
    }
    override async renderView(_context: RenderContext): Promise<TrustedHtml> {
        return renderLogsPageView({
            generateStandardHeader: (options) => this.layout.generateHeader(options),
            getIconSync: (iconName, options) => this.services.getIconSync(iconName, options),
            logLineLimits: VALID_LOG_LINE_LIMITS,
            selectedLineLimit: this.#viewSession.lineLimit,
            logSources: this.availableLogSources,
            selectedLogSource: this.logSource,
            selectedLogLevel: this.#viewSession.minimumLevel
        });
    }
    override async initializeShell(parameters: JsonObject | null = null, context: { signal?: AbortSignal } = {}): Promise<void> {
        await super.initializeShell(parameters, context);
        if (signalAborted(context.signal ?? null)) {
            return;
        }
        this.#viewSession.initialize();
        this.#viewSession.updateSource(this.logSource);
        this.applyTextZoom();
        this.#viewSession.renderBuffer();
        if (!this.services.isDetached()) {
            this.#detachActionController ??= createHeaderActionController({ owner: this.pageContext.presentationOwner, actionId: 'detach', contextId: 'logs' });
            this.#detachActionController.show({ onClick: openHeaderLogsWindow });
        }
        if (signalAborted(context.signal ?? null)) {
            return;
        }
        this.#visibility?.setEnabled(true);
        this.#visibility ??= observePresentedElement(this.#viewSession.ui.outputContainer, this.dependencies.mountScope, (presented) => {
            this.#presented = presented;
            if (presented) terminateHandledPromise(this.startLogsStream());
            else this.#transition.withdraw();
        });
    }
    bindPageEvents(): void {
        const ui = this.#viewSession.ui;
        const signal = this.pageLifecycle.beginListeners();
        const dispatchLogsAction = (resolved: { action: LogsActionId; actionElement: HTMLElement & { dataset: DOMStringMap & { action: string } } }): void | Promise<void> => {
            return dispatchLogsPageDelegatedAction(
                {
                    adjustTextSize: this.adjustTextSize,
                    logView: this.#viewSession,
                    downloadAll: (): Promise<void> => this.#downloadAll(signal),
                    changeLogLineLimit: (limit: number): void => this.#changeLogLineLimit(limit),
                    changeLogSource: (source: string): void => this.#changeLogSource(source),
                    changeLogLevel: (level: string): void => {
                        this.#viewSession.updateMinimumLevel(level);
                        terminateHandledPromise(this.startLogsStream());
                    }
                },
                resolved
            );
        };
        bindPageActionDispatcher({
            root: ui.root,
            signal,
            label: 'LogsPage',
            isAction: isLogsActionId,
            events: {
                click: {
                    mouseButton: 'primary',
                    preventDefault: 'always',
                    onAction: dispatchLogsAction
                },
                change: {
                    preventDefault: 'never',
                    onAction: dispatchLogsAction
                }
            }
        });
        bindLogSelectionCopy({ root: ui.output, signal, showNotification: (message, type) => this.feedback.show(message, type) });
        ui.root.addEventListener('scroll', this.#viewSession.handleScroll, { signal, passive: true });
    }
    async #downloadAll(signal: AbortSignal): Promise<void> {
        if (signal.aborted || isPageTerminating() || (this.#downloadOperation && !this.#downloadOperation.signal.aborted)) return;
        const button = this.#viewSession.ui.downloadButton;
        const operation = { button, signal, clearLoading: beginLoadingButtonWithClear(button) };
        this.#downloadOperation = operation;
        const release = (): void => {
            operation.clearLoading();
            if (this.#downloadOperation === operation) this.#downloadOperation = null;
        };
        signal.addEventListener('abort', release, { once: true });
        try {
            const response = await this.dependencies.api.system.exportLogs({ signal });
            if (this.#downloadOperation !== operation || signal.aborted || !button.isConnected || isPageTerminating()) return;
            await downloadAuthenticatedResponse(response);
        } catch (error) {
            const runtimeError = ensureError(error);
            if (signal.aborted || isAbortError(runtimeError) || isPageTerminating() || this.#downloadOperation !== operation) return;
            const code = readApiErrorField(runtimeError, 'code');
            const cause = resolveOperationCauseMessage(isString(code) ? code : null, runtimeError);
            const traceId = readApiErrorField(runtimeError, 'traceId');
            const fallback = i18n.t('logs.errors.download');
            const errorMessage = cause ?? (isString(traceId) && traceId ? `${fallback} ${i18n.t('app.errors.reference', { reference: traceId })}` : fallback);
            showOperationFailureNotification({
                error: runtimeError,
                operation: i18n.t('logs.actions.downloadAll'),
                errorMessage,
                showNotification: (message, level): void => this.feedback.show(message, level)
            });
        } finally {
            signal.removeEventListener('abort', release);
            release();
        }
    }
    readonly startLogsStream = async (): Promise<void> => {
        if (!this.#presented) return;
        this.#transition.prepare({ source: this.logSource, minimumLevel: this.logSource === CORE_LOG_SOURCE && this.#viewSession.minimumLevel !== 'DEFAULT' ? this.#viewSession.minimumLevel : null, lineLimit: this.#viewSession.lineLimit });
    };
    updateLogLineLimit(newLimit: number): void {
        this.#viewSession.updateLineLimit(newLimit);
    }
    readonly adjustTextSize = (delta: number): void => {
        if (!isNumber(delta) || !Number.isFinite(delta)) {
            return;
        }
        if (this.textZoomController) {
            this.textZoom = this.textZoomController.adjust({ pageDom: this.pageDom, dom: this.dependencies.dom }, delta);
        }
    };
    applyTextZoom(): void {
        if (this.textZoomController) {
            this.textZoom = this.textZoomController.applyZoom({ pageDom: this.pageDom, dom: this.dependencies.dom });
        }
    }
    override async onHide(): Promise<void> {
        this.#presented = false;
        this.#visibility?.setEnabled(false);
        this.#transition.withdraw();
        await super.onHide();
    }

    override async onDestroy(): Promise<void> {
        this.pageLifecycle.abortListeners();
        this.#downloadOperation?.clearLoading();
        this.#downloadOperation = null;
        this.#visibility?.dispose();
        this.#visibility = null;
        this.#transition.withdraw();
        this.#detachActionController?.dispose();
        this.#detachActionController = null;
        this.#viewSession.destroy();
    }

    #changeLogLineLimit(limit: number): void {
        void this.pageLifecycle
            .run(LOGS_ACTION_LINE_LIMIT_CHANGE, async () => {
                this.updateLogLineLimit(limit);
                await this.startLogsStream();
            })
            .catch((error) => {
                errorHandler.warn('LogsPage', 'Failed to change log line limit', error);
            });
    }

    #changeLogSource(source: string): void {
        void this.pageLifecycle
            .run(LOGS_ACTION_SOURCE_CHANGE, async () => {
                await this.updateLogSource(source);
            })
            .catch((error) => {
                errorHandler.warn('LogsPage', 'Failed to change log source', error);
            });
    }

    private async updateLogSource(source: string): Promise<void> {
        const trimmed = isString(source) ? source.trim() : '';
        if (!trimmed) {
            throw new Error('Log source change requires non-empty value');
        }
        if (!this.availableLogSources.includes(trimmed)) {
            throw new Error(`Log source "${trimmed}" is not available`);
        }
        if (trimmed === this.logSource) {
            return;
        }
        this.logSource = trimmed;
        persistLogsSourcePreference(this.dependencies.storage, trimmed);
        this.#viewSession.updateSource(trimmed);
        await this.startLogsStream();
    }
}
export { LogsPage };
