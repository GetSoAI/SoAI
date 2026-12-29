/* SoAI - Routed Translate workspace [frontend/assets/ts/pages/translate/TranslatePage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { StaticBasePage } from '@core/StaticBasePage.ts';
import { cancelReorderMotion } from '@core/animations/reorderMotion.ts';
import { isOwnedTranslationTaskId } from '@core/api/contracts/translationContracts.ts';
import { AsyncOnceGuard } from '@core/concurrency/AsyncOnce.ts';
import { runAbortable } from '@core/lifecycle/abortSignals.ts';
import { pendingFlagImages } from '@core/ui/dropdown/flagSelect.ts';
import { bindPageActionDispatcher } from '@core/dom/dataActionBinding.ts';
import { createMicrotaskScheduler } from '@core/primitives/microtaskScheduler.ts';
import { EVENT_CHANGE } from '@core/languageservice/constants.ts';
import { readDecodedModelCollection } from '@core/models/decodedModelCollection.ts';
import type { ModelCatalogSubscriber } from '@core/models/modelCatalogObservation.ts';
import { registerDirtyStateGuard } from '@core/navigationGuards.ts';
import { MODELS } from '@core/realtime/streammanager/resources/ids.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import { createWebSocketContractBinding, subscribeManagedWebSocketContracts } from '@core/realtime/websocketBatchSubscription.ts';
import type { BasePageDependencies } from '@core/routing/pages/pagetypes/public.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { WorkspaceController } from '@pages/translate/controllers/WorkspaceController.ts';
import { isTranslateActionId } from '@pages/translate/actions.ts';
import { createWorkspaceInputEvents } from '@pages/translate/controllers/workspaceInputDomain.ts';
import { createWorkspaceRenderer, optionalWorkspaceWindow, requireWorkspaceControls } from '@pages/translate/dom.ts';
import { translationDraftJournal } from '@pages/translate/state/pendingDraftState.ts';
import { renderTranslate } from '@pages/translate/view.ts';
import type { WorkspaceEditorState } from '@pages/translate/types.ts';

class TranslatePage extends StaticBasePage {
    readonly #subscribeModels: ModelCatalogSubscriber;
    #controller: WorkspaceController | null = null;
    #initialize = new AsyncOnceGuard<void>();

    constructor(subscribeModels: ModelCatalogSubscriber, dependencies: BasePageDependencies) {
        super('translate', { dependencies });
        this.#subscribeModels = subscribeModels;
    }

    override getRequiredResources(): string[] {
        return [MODELS];
    }

    override async renderView(): Promise<TrustedHtml> {
        return renderTranslate((options) => this.layout.generateHeader(options), {
            swap: this.services.getIconSync('replace', { size: 18 }),
            detect: this.services.getIconSync('automatic', { size: 16 })
        });
    }

    override async afterPageReveal(context: { signal?: AbortSignal } = {}): Promise<void> {
        await super.afterPageReveal(context);
        if (context.signal?.aborted) return;
        for (const shell of this.pageDom.query('.translate-workspace .dropdown-select[data-presence-suspended]')) {
            shell.removeAttribute('data-presence-suspended');
        }
    }

    override async bindPageEvents(context: { signal?: AbortSignal } = {}): Promise<void> {
        if (context.signal?.aborted || this.#controller !== null) return;
        await this.#initialize.run(async () => {
            const user = this.dependencies.auth.getCurrentUser();
            if (user === null) throw new Error('Translate requires an account.');
            const ui = requireWorkspaceControls(this.pageDom);
            const listenerSignal = this.pageLifecycle.beginListeners();
            const { admission } = this.dependencies.mountScope;
            const current = (): boolean => !listenerSignal.aborted && admission.isCurrent();
            let models: readonly ModelData[] = [];
            const editor: WorkspaceEditorState = { composing: false, swapMotion: null };
            const renderControls = createWorkspaceRenderer(ui, this.dependencies.languageService);
            const render = createMicrotaskScheduler(
                () => {
                    const workspaceController = this.#controller;
                    if (workspaceController === null) return;
                    renderControls(workspaceController, models, editor.composing);
                    const swapMotion = editor.swapMotion;
                    editor.swapMotion = null;
                    swapMotion?.play();
                },
                { label: 'TranslateRender', isDisposed: () => !current() }
            );
            const controller = new WorkspaceController({
                api: this.dependencies.api,
                userId: user.id,
                signal: listenerSignal,
                current,
                isComposing: () => editor.composing,
                canMutate: () => current() && admission.canMutate(),
                render,
                notify: (message, type) => this.feedback.show(message, type),
                report: (error) => this.feedback.handle(error, 'Translation workspace', { presentation: 'inline', severity: 'warn' }),
                journal: translationDraftJournal(this.dependencies.storage.optionalRecords, user.id, current)
            });
            this.#controller = controller;
            const run = (operation: string, action: () => Promise<void>): void => this.pageLifecycle.runDetached(operation, action);
            const flush = async (): Promise<void> => {
                await controller.flush();
            };
            let guardBound = false;
            const bindGuard = (): void => {
                if (guardBound || !current() || !admission.isActive()) return;
                this.pageResources.track(registerDirtyStateGuard(() => !editor.composing && controller.flush(), { owner: this.services.mountScope, hasUnsavedChanges: () => editor.composing || controller.hasPendingDraft, isDestructionBlocked: () => editor.composing, getProtectionRevision: () => `${controller.editRevision}:${editor.composing}` }));
                guardBound = true;
            };
            this.pageResources.track(
                this.services.mountScope.presentation.subscribe(() => {
                    bindGuard();
                    render();
                    if (current() && admission.canMutate()) {
                        run('TranslateResume', flush);
                    }
                })
            );
            bindGuard();
            const scheduleSave = this.services.createDebouncedHandler(() => run('TranslateSave', flush), 300);
            this.pageResources.track(scheduleSave.cancel);
            this.pageResources.track(() => cancelReorderMotion(ui.panes));
            const inputEvents = createWorkspaceInputEvents({ ui, controller, editor, resources: this.pageResources, render, scheduleSave, finishComposition: () => run('TranslateComposition', () => controller.finishComposition()), copyToClipboard: (text) => this.services.copyToClipboard(text) });
            bindPageActionDispatcher({
                root: ui.root,
                signal: listenerSignal,
                label: 'TranslatePage',
                isAction: isTranslateActionId,
                events: { click: inputEvents.click, change: inputEvents.change, input: inputEvents.input }
            });
            this.pageResources.on(ui.root.ownerDocument, EVENT_CHANGE, render);
            this.#observeWorkspace(controller, user.id, listenerSignal, run, optionalWorkspaceWindow(ui), render, (value) => (models = value));
            await runAbortable(listenerSignal, async () => {
                await controller.reconcile();
                if (!current()) return;
                renderControls(controller, models, editor.composing);
                const pending = pendingFlagImages(ui.root, { includeOptions: true });
                if (pending) await pending;
            });
        });
    }

    #observeWorkspace(controller: WorkspaceController, userId: number, listenerSignal: AbortSignal, run: (operation: string, action: () => Promise<void>) => void, view: Window | null, render: () => void, updateModels: (models: readonly ModelData[]) => void): void {
        const refresh = (): void => run('TranslateRefresh', () => controller.reconcile());
        if (view !== null) this.pageResources.on(view, 'focus', refresh);
        this.pageResources.track(
            this.streaming.subscribeResourceValue(MODELS, (value) => {
                const decoded = readDecodedModelCollection(value);
                if (decoded !== null) updateModels(decoded);
                render();
            })
        );
        const refreshModels = this.services.createDebouncedHandler(() => run('TranslateModels', () => controller.models.refresh()), 400);
        this.pageResources.track(refreshModels.cancel);
        this.pageResources.track(this.#subscribeModels(refreshModels));
        this.pageResources.track(
            this.streaming.runtime().tasks.subscribeTerminalTasks((event) => {
                if (isOwnedTranslationTaskId(userId, event.taskId)) {
                    run('TranslateTerminal', async () => {
                        await controller.refreshTerminalTask(event.taskId);
                    });
                }
            })
        );
        this.pageResources.track(
            subscribeManagedWebSocketContracts({
                label: 'TranslatePage',
                signal: listenerSignal,
                events: [createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.connected, handler: refresh })]
            })
        );
    }

    protected override beforePageRefreshCleanup(): void {
        this.#cleanupWorkspace();
    }

    override async onDestroy(): Promise<void> {
        this.#cleanupWorkspace();
    }

    #cleanupWorkspace(): void {
        this.pageLifecycle.abortListeners('translate-teardown');
        this.#controller?.dispose();
        this.#controller = null;
        this.#initialize = new AsyncOnceGuard<void>();
    }
}

export { TranslatePage };
