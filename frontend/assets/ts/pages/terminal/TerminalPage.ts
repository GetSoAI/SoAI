/* SoAI - Terminal routed page [frontend/assets/ts/pages/terminal/TerminalPage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { BasePageDependencies } from '@core/routing/pages/pagetypes/public.ts';
import { bindPageActionDispatcher } from '@core/dom/dataActionBinding.ts';
import { replaceChildrenFromHtml } from '@core/dom/html.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { createHeaderActionController, type HeaderActionController } from '@core/headerActionBus.ts';
import { i18n } from '@core/i18n/index.ts';
import { registerUnsavedChangesGuard } from '@core/navigationGuards.ts';
import { PageActionsMenuManager } from '@core/pageActionsMenu.ts';
import { closeDetachedRuntimeWindowsByPage, openDetachedRuntimeWindow } from '@core/runtimeenv/public.ts';
import { createModuleLogger } from '@core/runtime/runtimeContext.ts';
import { securityApi, type TrustedHtml } from '@core/security/public.ts';
import { StaticBasePage, type RenderContext } from '@core/StaticBasePage.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { isPTYTerminalConnectError, PTYTerminalView, TERMINAL_FONT_SIZE } from '@features/terminal/public.ts';
import { isTerminalActionId, TERMINAL_ACTION_CLEAR, TERMINAL_ACTION_FOCUS, TERMINAL_ACTION_TEXT_DECREASE, TERMINAL_ACTION_TEXT_INCREASE, TERMINAL_ACTION_TEXT_RESET, type TerminalActionId } from '@pages/terminal/actions.ts';
import { requireTerminalUi } from '@pages/terminal/dom.ts';
import { getStoredTerminalFontSize, saveStoredTerminalFontSize } from '@pages/terminal/services/textZoomStorage.ts';
import type { TerminalUiRefs } from '@pages/terminal/types.ts';
import { renderTerminalPageView, renderTerminalUnavailableHtml } from '@pages/terminal/view.ts';

export const PAGE_ID = 'terminal';

const terminalLogger = createModuleLogger('TerminalPage', { defaultLevel: 'info' });
const log = terminalLogger;

class TerminalPage extends StaticBasePage {
    #ptyView: PTYTerminalView | null = null;
    #navigationGuardCleanup: (() => void) | null = null;
    #detachActionController: HeaderActionController | null = null;
    readonly #menu = new PageActionsMenuManager({ host: this.pageResources, alwaysDropdown: true, selectors: { wrapper: '.terminal-toolbar', trigger: '#terminal-more' } });
    #ui: TerminalUiRefs | null = null;

    constructor(basePageDependencies: BasePageDependencies) {
        super(PAGE_ID, { dependencies: basePageDependencies });
    }

    override getRequiredResources(): string[] {
        return [];
    }

    override async beforeRender(parameters: JsonObject = {}): Promise<JsonObject> {
        const context = await super.beforeRender(parameters);
        return context ?? {};
    }

    override async renderView(_context: RenderContext): Promise<TrustedHtml> {
        return renderTerminalPageView();
    }

    override async afterRender(_context: RenderContext): Promise<void> {
        this.#ui = requireTerminalUi(this.pageDom);
        if (!this.#menu.initialize(this.#ui.root, this.pageDom.requireHTMLElement('.terminal-toolbar', this.#ui.root))) throw new Error('Terminal menu missing');
        this.#syncDetachAction();
    }

    #getStoredFontSize(): number {
        return getStoredTerminalFontSize(this.dependencies.storage, TERMINAL_FONT_SIZE.DEFAULT);
    }

    #saveFontSize(fontSize: number): void {
        saveStoredTerminalFontSize(this.dependencies.storage, TERMINAL_FONT_SIZE.DEFAULT, fontSize);
    }

    #syncDetachAction(): void {
        if (this.services.isDetached()) return;
        this.#detachActionController ??= createHeaderActionController({ owner: this.pageContext.presentationOwner, actionId: 'detach', contextId: 'terminal' });
        this.#detachActionController.show({ onClick: () => this.#openDetachedWindow() });
    }

    #openDetachedWindow(): void {
        closeDetachedRuntimeWindowsByPage(PAGE_ID);
        openDetachedRuntimeWindow(PAGE_ID, { title: i18n.t('pages.terminal.title') });
    }

    async #initializePtyTerminal(signal?: AbortSignal): Promise<void> {
        const ui = this.#ui;
        if (!ui) {
            throw new Error('Terminal UI missing');
        }
        const savedFontSize = this.#getStoredFontSize();
        this.#ptyView = new PTYTerminalView({
            owner: this.dependencies.mountScope,
            container: ui.shell,
            fontSize: savedFontSize,
            onSessionCreated: (sessionId) => {
                log('debug', `PTY session created: ${sessionId}`);
            },
            onSessionClosed: (sessionId, exitCode) => {
                log('debug', `PTY session closed: ${sessionId}, exit code: ${exitCode}`);
                this.#unregisterNavigationGuard();
            },
            onError: (error) => {
                log('error', `PTY error: ${error}`);
            },
            onBusyStateChanged: (busy) => {
                if (!this.dependencies.mountScope.admission.isCurrent()) return;
                if (busy) {
                    this.#registerNavigationGuard();
                } else {
                    this.#unregisterNavigationGuard();
                }
            }
        });
        await this.#ptyView.mount(signal);
    }

    async #handleTerminalInitializeError(error: Error): Promise<void> {
        const code = isPTYTerminalConnectError(error) ? error.code : null;
        const message = code === 'feature_disabled' ? i18n.t('terminal.unavailable.featureDisabled') : code === 'forbidden_error' ? i18n.t('terminal.unavailable.forbidden') : i18n.t('terminal.unavailable.generic');
        log('warn', 'Terminal initialization failed', { code, error });
        const view = this.#ptyView;
        await view?.dispose();
        if (this.#ptyView === view) this.#ptyView = null;

        const ui = this.#ui;
        if (!ui) {
            throw new Error('Terminal UI missing');
        }

        const title = i18n.t('terminal.unavailable.title');
        const unavailableHtml = renderTerminalUnavailableHtml({
            title,
            message,
            escapeHtml: (value: string) => securityApi.escapeHtml(value)
        });
        replaceChildrenFromHtml({
            element: ui.shell,
            html: securityApi.sanitizeHtml(unavailableHtml),
            context: ui.shell
        });

        this.#menu.hide(false);
        this.#updateControls();
    }

    #registerNavigationGuard(): void {
        if (this.#navigationGuardCleanup) return;
        this.#navigationGuardCleanup = registerUnsavedChangesGuard({
            owner: this.dependencies.mountScope,
            id: 'terminal-command-guard',
            hasUnsavedChanges: (): boolean => this.#ptyView?.busy === true,
            getMessage: (): string => i18n.t('terminal.confirmations.commandRunning'),
            confirmNavigation: async (context): Promise<boolean> =>
                await requireDialogsService().showConfirmation({
                    owner: this.pageContext.presentationOwner,
                    signal: context.signal,
                    message: i18n.t('terminal.confirmations.commandRunning'),
                    variant: 'warning'
                })
        });
    }

    #unregisterNavigationGuard(): void {
        this.#navigationGuardCleanup?.();
        this.#navigationGuardCleanup = null;
    }

    override async startLiveUpdates(parameters: JsonObject, context: { signal?: AbortSignal } = {}): Promise<void> {
        await super.startLiveUpdates(parameters, context);
        try {
            await this.#initializePtyTerminal(context.signal);
            if (context.signal?.aborted) {
                return;
            }
            this.#updateControls();
        } catch (error) {
            const runtimeError = ensureError(error);
            if (context.signal?.aborted || isAbortError(runtimeError)) {
                return;
            }
            await this.#handleTerminalInitializeError(runtimeError);
        }
    }

    override async afterPageReveal(context: { signal?: AbortSignal } = {}): Promise<void> {
        await super.afterPageReveal(context);
        if (!context.signal?.aborted) this.#ptyView?.focus();
    }

    bindPageEvents(): void {
        const ui = this.#ui;
        if (!ui) {
            throw new Error('Terminal UI missing');
        }
        const signal = this.pageLifecycle.beginListeners();
        bindPageActionDispatcher({
            root: ui.root,
            signal,
            label: 'TerminalPage',
            isAction: isTerminalActionId,
            events: {
                click: {
                    mouseButton: 'primary',
                    preventDefault: 'always',
                    onAction: ({ action }): void => this.#handleClick(action)
                }
            }
        });
    }

    #handleClick(action: TerminalActionId): void {
        switch (action) {
            case TERMINAL_ACTION_CLEAR:
                this.#ptyView?.clear();
                return;
            case TERMINAL_ACTION_TEXT_INCREASE:
                this.#adjustFontSize(1);
                return;
            case TERMINAL_ACTION_TEXT_DECREASE:
                this.#adjustFontSize(-1);
                return;
            case TERMINAL_ACTION_TEXT_RESET:
                this.#adjustFontSize('reset');
                return;
            case TERMINAL_ACTION_FOCUS:
                this.#ptyView?.focus();
                return;
        }
    }

    #adjustFontSize(delta: 1 | -1 | 'reset'): void {
        if (!this.#ptyView || !this.dependencies.mountScope.admission.canMutate()) return;
        const newSize = delta === 'reset' ? TERMINAL_FONT_SIZE.DEFAULT : this.#ptyView.fontSize + delta;
        this.#ptyView.fontSize = newSize;
        this.#saveFontSize(this.#ptyView.fontSize);
        this.#updateControls();
    }

    override async onDestroy(): Promise<void> {
        this.pageLifecycle.abortListeners();
        this.#menu.dispose();
        this.#unregisterNavigationGuard();
        this.#detachActionController?.dispose();
        this.#detachActionController = null;
        const view = this.#ptyView;
        await view?.dispose();
        if (this.#ptyView === view) this.#ptyView = null;
        this.#ui = null;
    }

    #updateControls(): void {
        const root = this.#ui?.root;
        if (!root) throw new Error('Terminal UI missing');
        const fontSize = this.#ptyView?.fontSize;
        const setDisabled = (selector: string, disabled: boolean): void => {
            const button = this.pageDom.requireHTMLElement(selector, root);
            if (!(button instanceof HTMLButtonElement)) throw new TypeError('Terminal control must be a button');
            button.disabled = disabled;
        };
        setDisabled('#terminal-more', fontSize === undefined);
        setDisabled('#terminal-text-increase', fontSize === undefined || fontSize >= TERMINAL_FONT_SIZE.MAX);
        setDisabled('#terminal-text-decrease', fontSize === undefined || fontSize <= TERMINAL_FONT_SIZE.MIN);
        setDisabled('#terminal-text-reset', fontSize === undefined || fontSize === TERMINAL_FONT_SIZE.DEFAULT);
        setDisabled('#terminal-clear', fontSize === undefined);
    }
}

export { TerminalPage };
