/* SoAI - Automation page controller [frontend/assets/ts/pages/automation/controllers/AutomationPageController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getWindow } from '@core/environment/public.ts';
import { CHANGED_EVENTS } from '@core/storage/service/constants.ts';
import { LOCALIZATION_CHANGED_EVENT } from '@core/localization/public.ts';
import { createMicrotaskScheduler } from '@core/primitives/microtaskScheduler.ts';
import { resolveAutomationWeekStart } from '@pages/automation/widgets/calendar/locale.ts';
import { buildAutomationWindowSignature, resolveBufferedAutomationWindow } from '@pages/automation/controllers/automationWindow.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { ChangeNotificationSource } from '@core/primitives/changeNotificationSource.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import type { AutomationActionId } from '@features/automation/public.ts';
import { AutomationPageActivationController } from '@pages/automation/controllers/AutomationPageActivationController.ts';
import { AutomationCalendarTransitionController } from '@pages/automation/controllers/AutomationCalendarTransitionController.ts';
import { dispatchAutomationPageAction, type AutomationPageActionDispatcherHost } from '@pages/automation/controllers/automationPageActionDispatcher.ts';
import type { ControllerDependencies, ControllerRuntimeDependencies } from '@pages/automation/controllers/contracts.ts';
import { createAutomationPageEnvironment } from '@pages/automation/controllers/AutomationPageRuntime.ts';
import { AutomationPageDataController } from '@pages/automation/controllers/AutomationPageDataController.ts';
import { AutomationPageErrorNotifier } from '@pages/automation/controllers/AutomationPageErrorNotifier.ts';
import { AutomationPageInteractionController } from '@pages/automation/controllers/AutomationPageInteractionController.ts';
import { AutomationPageOperationRunner } from '@pages/automation/controllers/AutomationPageOperationRunner.ts';
import { AutomationPageRealtimeController } from '@pages/automation/controllers/AutomationPageRealtimeController.ts';
import { AutomationPageRenderScheduler } from '@pages/automation/controllers/AutomationPageRenderScheduler.ts';
import { AutomationPreferencesState } from '@pages/automation/controllers/AutomationPreferencesState.ts';
import type { AutomationPageUiConnectionsController } from '@pages/automation/controllers/AutomationPageUiConnectionsController.ts';
import { createInitialAutomationPageState } from '@pages/automation/controllers/automationPageState.ts';
import { resetAutomationPagePreferencesAndRefresh, shiftAutomationPageVisiblePeriod } from '@pages/automation/controllers/effects.ts';
import { AutomationPageViewController } from '@pages/automation/controllers/AutomationPageViewController.ts';
import { AutomationWindowRunsPaneController } from '@pages/automation/controllers/windowrunstoolbar/paneController.ts';
import { AUTOMATION_SPLIT_MAX_PERCENT, AUTOMATION_SPLIT_MIN_PERCENT, persistAutomationPagePreferences } from '@pages/automation/state/preferences.ts';
import type { AutomationPageState } from '@pages/automation/types.ts';
import { AUTOMATION_DEFAULT_HOUR_HEIGHT_PX, AUTOMATION_DEFAULT_MONTH_MAX_ZONES_PER_DAY } from '@pages/automation/widgets/calendar/constants.ts';

class AutomationPageController {
    readonly #dependencies: ControllerRuntimeDependencies;
    readonly #pageResources: ControllerDependencies['pageResources'];
    readonly #activationController: AutomationPageActivationController;
    readonly #actionHost: AutomationPageActionDispatcherHost;
    readonly #calendarTransition: AutomationCalendarTransitionController;
    readonly #dataController: AutomationPageDataController;
    readonly #errorNotifier: AutomationPageErrorNotifier;
    readonly #interactionController: AutomationPageInteractionController;
    readonly #operationRunner: AutomationPageOperationRunner;
    readonly #renderScheduler: AutomationPageRenderScheduler;
    readonly #realtimeController: AutomationPageRealtimeController;
    readonly #viewController: AutomationPageViewController;
    readonly #windowRunsPane: AutomationWindowRunsPaneController;
    readonly #preferencesStatus = new AutomationPreferencesState();
    readonly #renderRequests = new ChangeNotificationSource();
    readonly #unsubscribeRenderRequests: () => void;
    #connectionSignal: AbortSignal | null = null;
    #destroyed = false;
    #hourHeightPx = AUTOMATION_DEFAULT_HOUR_HEIGHT_PX;
    #monthMaxChipsPerDay = AUTOMATION_DEFAULT_MONTH_MAX_ZONES_PER_DAY;
    #runningAutomationIds: ReadonlySet<string> = new Set();
    #state: AutomationPageState;
    readonly #getState = (): AutomationPageState => this.#state;
    readonly #setState = (next: AutomationPageState): void => {
        const previous = this.#state;
        this.#state = next;
        if (resolveBufferedAutomationWindow(previous).signature !== resolveBufferedAutomationWindow(next).signature || previous.automationRegistryOffset !== next.automationRegistryOffset || previous.automationRegistryLimit !== next.automationRegistryLimit) this.#dataController.noteWindowChanged();
        if (buildAutomationWindowSignature(previous) !== buildAutomationWindowSignature(next)) this.#windowRunsPane.reconcileSelection(next.zones, buildAutomationWindowSignature(next));
    };

    constructor(dependencies: ControllerDependencies) {
        this.#dependencies = createAutomationPageEnvironment(dependencies);
        this.#pageResources = dependencies.pageResources;
        const runtime = this.#dependencies;
        this.#state = createInitialAutomationPageState();
        this.#errorNotifier = new AutomationPageErrorNotifier({ showNotification: runtime.showNotification });
        this.#calendarTransition = new AutomationCalendarTransitionController({
            calendarRoot: dependencies.ui.calendarRoot,
            requestAnimationFrame: (callback) => runtime.requestAnimationFrame(callback)
        });
        this.#operationRunner = new AutomationPageOperationRunner({
            runWithBoundary: runtime.runWithBoundary,
            errorNotifier: this.#errorNotifier
        });
        this.#dataController = new AutomationPageDataController({
            dataService: dependencies.dataService,
            getState: this.#getState,
            setState: this.#setState,
            queueRender: () => this.#renderRequests.notify(),
            isDestroyed: () => this.#destroyed,
            setTimeout: runtime.setTimeout,
            clearTimer: runtime.clearTimer
        });
        this.#realtimeController = new AutomationPageRealtimeController({
            runActivity: dependencies.runActivity,
            data: this.#dataController,
            queueRender: () => this.#renderRequests.notify(),
            setRunningAutomationIds: (next) => {
                this.#runningAutomationIds = next;
            }
        });
        this.#interactionController = new AutomationPageInteractionController({
            initialization: {
                owner: dependencies.owner,
                requireHTMLElement: runtime.requireHTMLElement,
                modalPresenter: dependencies.modalPresenter,
                dataService: dependencies.dataService,
                awaitListingTask: dependencies.awaitListingTask,
                getIconSync: runtime.getIconSync,
                getState: this.#getState,
                setState: this.#setState,
                refreshData: () => this.#dataController.refresh(),
                showNotification: runtime.showNotification,
                storage: dependencies.storage,
                isPreferencesCorrupt: () => this.#preferencesStatus.isCorrupt
            },
            ui: dependencies.ui,
            applySplit: (value) => this.#applySplit(value),
            getHourHeightPx: () => this.#hourHeightPx,
            requestAnimationFrame: runtime.requestAnimationFrame,
            setTimeout: runtime.setTimeout,
            clearTimer: runtime.clearTimer,
            setMonthMaxChipsPerDay: (value) => {
                this.#monthMaxChipsPerDay = value;
            },
            queueRender: () => this.#renderRequests.notify(),
            run: (operation, task) => this.#operationRunner.run(operation, task),
            realtimeConnect: (signal) => this.#realtimeController.connect(signal),
            shiftVisiblePeriod: (offset) => this.#shiftVisiblePeriod(offset)
        });
        this.#windowRunsPane = new AutomationWindowRunsPaneController({
            owner: dependencies.owner,
            dataService: dependencies.dataService,
            getState: this.#getState,
            setState: this.#setState,
            refreshData: () => this.#dataController.refresh(),
            showNotification: runtime.showNotification,
            queueRender: () => this.#renderRequests.notify(),
            run: (operation, task) => this.#operationRunner.run(operation, task),
            closeOccurrenceModal: () => this.#interactionController.getOccurrenceModal()?.close()
        });
        this.#viewController = new AutomationPageViewController({
            ui: dependencies.ui,
            replaceElementContent: runtime.replaceElementContent,
            flushDOMUpdates: runtime.flushDOMUpdates,
            getIconSync: runtime.getIconSync,
            getHourHeightPx: () => this.#hourHeightPx,
            getMonthMaxChipsPerDay: () => this.#monthMaxChipsPerDay,
            getRunningAutomationIds: () => this.#runningAutomationIds,
            getDataStatus: () => this.#dataController.getStatus(),
            isPreferencesCorrupt: () => this.#preferencesStatus.isCorrupt,
            queueRender: () => this.#renderRequests.notify(),
            windowRunsPane: this.#windowRunsPane,
            getConnections: () => this.#interactionController.getConnections()
        });
        this.#renderScheduler = new AutomationPageRenderScheduler({
            run: (operation, task) => this.#operationRunner.runAsync(operation, task),
            isDestroyed: () => this.#destroyed,
            render: () => {
                if (this.#destroyed) return;
                this.#calendarTransition.playPending(this.#viewController.render(this.#state));
                this.#interactionController.getOccurrenceModal()?.syncZones(this.#state.zones, this.#state.calendarSettings, !this.#dataController.getStatus().stale);
            }
        });
        this.#unsubscribeRenderRequests = this.#renderRequests.subscribe(() => this.#renderScheduler.queue());
        this.#activationController = new AutomationPageActivationController({
            storage: dependencies.storage,
            root: dependencies.ui.root,
            initialSelection: dependencies.initialSelection,
            getState: this.#getState,
            setState: this.#setState,
            setHourHeightPx: (value) => {
                this.#hourHeightPx = value;
            },
            applySplit: (percent) => this.#applySplit(percent),
            queueRender: () => this.#renderRequests.notify(),
            refreshData: () => this.#dataController.refresh(),
            waitForRenderIdle: (signal) => this.#renderScheduler.waitForIdle(signal),
            getStyleProp: runtime.getStyleProp,
            showWarningNotification: (message) => runtime.showNotification(message, 'warning'),
            preferencesStatus: this.#preferencesStatus
        });
        this.#actionHost = {
            owner: dependencies.owner,
            state: {
                ui: dependencies.ui,
                dataService: dependencies.dataService,
                getState: this.#getState,
                setState: this.#setState,
                persistPreferences: () => persistAutomationPagePreferences(dependencies.storage, this.#state, this.#preferencesStatus.isCorrupt),
                queueRender: () => this.#renderRequests.notify(),
                refreshData: () => this.#dataController.refresh(),
                retryPageData: () => this.#dataController.retry(),
                stageCalendarTransition: (direction, signature, variant = 'standard') => this.#calendarTransition.stage(direction, signature, variant),
                setTimeout: runtime.setTimeout,
                showNotification: runtime.showNotification,
                navigateToConversation: runtime.navigateToConversation
            },
            controllers: {
                getEditor: () => this.#interactionController.getEditor(),
                getCalendarSettings: () => this.#interactionController.getCalendarSettingsController(),
                getOccurrenceModal: () => this.#interactionController.getOccurrenceModal(),
                requestCenterPeriodAfterNextRender: () => this.#requireConnections().requestCenterPeriodAfterNextRender(),
                requestCenterNowLineAfterNextRender: () => this.#requireConnections().requestCenterNowLineAfterNextRender(),
                centerNowLineNow: () => this.#requireConnections().centerNowLineNow(),
                animateVisiblePeriod: (direction) => this.#requireConnections().animateVisiblePeriod(direction),
                run: (operation, task) => this.#operationRunner.run(operation, task),
                reportRefreshFailure: (error) => this.#errorNotifier.notifyRefreshFailureOnce(error),
                isPreferencesCorrupt: () => this.#preferencesStatus.isCorrupt,
                resetPreferences: () => this.#resetPreferences()
            },
            windowRuns: {
                enterWindowRunsSelectMode: () => this.#windowRunsPane.enterSelectMode(),
                exitWindowRunsSelectMode: () => this.#windowRunsPane.exitSelectMode(),
                toggleWindowRunsOccurrenceSelected: (zoneKey, event) => this.#windowRunsPane.toggleOccurrenceSelected(zoneKey, event),
                batchDeleteWindowRunsOccurrences: () => this.#windowRunsPane.batchDelete(),
                deleteWindowRunsOccurrence: (zoneKey) => this.#windowRunsPane.deleteOne(zoneKey)
            }
        };
    }

    async initializeShell(signal: AbortSignal | null = null): Promise<void> {
        await this.#activationController.initializeShell();
        throwIfAborted(signal);
        this.#interactionController.initialize();
    }

    async activate(signal: AbortSignal | null = null): Promise<void> {
        await this.#activationController.activate(signal);
    }
    connect(signal: AbortSignal): void {
        this.#connectionSignal = signal;
        if (signal.aborted || this.#activationController.isPreferencesCorrupt()) {
            return;
        }
        this.#interactionController.connect(signal);
        let firstDay = resolveAutomationWeekStart();
        const reconcile = createMicrotaskScheduler(
            () => {
                const next = resolveAutomationWeekStart();
                if (firstDay === next) return;
                firstDay = next;
                if (this.#state.viewMode === 'day') return;
                this.#dataController.noteWindowChanged();
                this.#windowRunsPane.reconcileSelection(this.#state.zones, buildAutomationWindowSignature(this.#state));
                this.#renderRequests.notify();
                this.#dataController.requestRefresh();
            },
            { isDisposed: () => signal.aborted || this.#destroyed }
        );
        this.#pageResources.on(getWindow(), LOCALIZATION_CHANGED_EVENT, reconcile, { signal });
        this.#pageResources.on(getWindow(), CHANGED_EVENTS.firstDayOfWeek, reconcile, { signal });
    }
    onConfigurationModalOpen(modal: Element): void {
        this.#interactionController.onConfigurationModalOpen(modal);
    }
    onConfigurationModalClose(): void {
        this.#interactionController.onConfigurationModalClose();
    }

    onCalendarSettingsModalOpen(modal: Element): void {
        this.#interactionController.onCalendarSettingsModalOpen(modal);
    }

    onCalendarSettingsModalClose(): void {
        this.#interactionController.onCalendarSettingsModalClose();
    }

    destroy(): void {
        this.#destroyed = true;
        this.#monthMaxChipsPerDay = AUTOMATION_DEFAULT_MONTH_MAX_ZONES_PER_DAY;
        const failures: Error[] = [];
        runCleanupStepCollectingFailure(() => this.#renderScheduler.dispose(), failures);
        runCleanupStepCollectingFailure(this.#unsubscribeRenderRequests, failures);
        runCleanupStepCollectingFailure(() => this.#renderRequests.clear(), failures);
        runCleanupStepCollectingFailure(() => this.#calendarTransition.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#realtimeController.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#dataController.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#windowRunsPane.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#viewController.destroy(), failures);
        runCleanupStepCollectingFailure(() => this.#interactionController.destroy(), failures);
        runCleanupStepCollectingFailure(() => this.#activationController.clearPreferencesCorruptError(), failures);
        throwCollectedCleanupFailures(failures);
        this.#connectionSignal = null;
    }

    handleAction(actionId: AutomationActionId, element: HTMLElement, event: Event | null = null): void {
        dispatchAutomationPageAction(this.#actionHost, actionId, element, event);
    }

    #resetPreferences(): void {
        this.#operationRunner.run('automation:preferences:reset', async () => {
            await resetAutomationPagePreferencesAndRefresh({
                storage: this.#dependencies.storage,
                getState: this.#getState,
                setState: this.#setState,
                applySplit: (percent) => this.#applySplit(percent),
                initializeInteractions: () => this.#interactionController.initialize(),
                reconnectInteractions: () => {
                    if (this.#connectionSignal && !this.#connectionSignal.aborted) {
                        this.#interactionController.connect(this.#connectionSignal);
                    }
                },
                queueRender: () => this.#renderRequests.notify(),
                refreshData: () => this.#dataController.refresh(),
                showSuccessNotification: (message) => this.#dependencies.showNotification(message, 'success'),
                clearPreferencesCorruptError: () => this.#preferencesStatus.clear()
            });
        });
    }

    #applySplit(percent: number): void {
        this.#dependencies.ui.root.style.setProperty('--automation-primary-width', `${clampNumber(percent, AUTOMATION_SPLIT_MIN_PERCENT, AUTOMATION_SPLIT_MAX_PERCENT)}%`);
    }

    #requireConnections(): AutomationPageUiConnectionsController {
        const connections = this.#interactionController.getConnections();
        if (!connections) {
            throw new Error('Automation page connections are not initialized');
        }
        return connections;
    }

    async #shiftVisiblePeriod(offset: number): Promise<void> {
        await shiftAutomationPageVisiblePeriod(
            {
                getState: this.#getState,
                setState: this.#setState,
                queueRender: () => this.#renderRequests.notify(),
                refreshDataWithBoundary: () => this.#dependencies.runWithBoundary('automation:scrollNavigate', async () => this.#dataController.refresh()),
                cancelPendingScrollShift: () => this.#interactionController.cancelPendingScrollShift(),
                reportRefreshFailure: (error) => this.#errorNotifier.notifyRefreshFailureOnce(error)
            },
            offset
        );
    }
}

export { AutomationPageController };
