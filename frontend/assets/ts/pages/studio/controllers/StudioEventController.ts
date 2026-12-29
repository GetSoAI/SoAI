/* SoAI - Studio delegated event routing [frontend/assets/ts/pages/studio/controllers/StudioEventController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isReducedAnimationScope } from '@core/animations/speed.ts';
import type { FileBrowserTaskObserver } from '@core/fileexplorerbrowser/types.ts';
import { createStudioAttachmentController } from '@pages/studio/modals/attachmentController.ts';
import { StudioConfigurationController } from '@pages/studio/modals/configurationController.ts';
import { handleChoiceChipEvent } from '@core/ui/controls/choicechips/interaction.ts';
import { handleSegmentedControlEvent } from '@core/ui/controls/segmentedcontrol/interaction.ts';
import { isStudioActionId, STUDIO_ACTIONS, type StudioActionId } from '@pages/studio/actions.ts';
import { ComposerDragController } from '@pages/studio/controllers/ComposerDragController.ts';
import { DeepLinkController } from '@pages/studio/controllers/DeepLinkController.ts';
import { RecipeController } from '@pages/studio/controllers/RecipeController.ts';
import { JobMenuController } from '@pages/studio/controllers/JobMenuController.ts';
import { JobActionsController } from '@pages/studio/controllers/JobActionsController.ts';
import type { StudioPageController } from '@pages/studio/controllers/StudioPageController.ts';
import { ViewerController } from '@pages/studio/controllers/ViewerController.ts';
import { isStudioMode, isStudioView, type StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { firstProducedIndex } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { stageBatchJobs } from '@pages/studio/state/stageBatchState.ts';

const isGenerateShortcut = (event: KeyboardEvent, enterGenerates: boolean): boolean => {
    const target = event.target;
    if (event.key !== 'Enter' || event.isComposing || event.repeat || !(target instanceof Element)) return false;
    if (event.ctrlKey || event.metaKey) return target.closest('.studio-pane--composer') !== null;
    return enterGenerates && !event.shiftKey && !event.altKey && target.id === 'studio-prompt';
};

class StudioEventController {
    readonly #controller: StudioPageController;
    readonly jobActions: JobActionsController;
    readonly viewer: ViewerController;
    readonly configuration: StudioConfigurationController;
    readonly #drag: ComposerDragController;
    readonly #recipe: RecipeController;
    readonly #menu: JobMenuController;
    readonly #openSavedPrompts: () => void;

    readonly #attachment: ReturnType<typeof createStudioAttachmentController>;
    readonly deepLinks: DeepLinkController;

    constructor(controller: StudioPageController, openSavedPrompts: () => void, awaitListingTask: FileBrowserTaskObserver) {
        this.#openSavedPrompts = openSavedPrompts;
        this.#controller = controller;
        this.#attachment = createStudioAttachmentController(controller.host, controller.inputs, awaitListingTask);
        this.#recipe = new RecipeController(controller.host, controller.jobs, controller.fields, controller.inputs);
        const { host } = controller;
        this.configuration = new StudioConfigurationController({ owner: host.owner, state: host.state, feedback: host.feedback, storage: host.storage, preferencesApi: host.preferencesApi, presets: host.api.studio.presets, toggle: host.ui.configurationToggle, run: (label, task) => host.run(label, task) }, { applyPreferences: (previous, next) => controller.preferencesChanged(previous, next), replaceDraft: (draft, mode) => this.#recipe.replaceDraft(draft, mode) });
        this.jobActions = new JobActionsController(controller.host, { jobs: controller.jobs, stage: controller.stage, submission: controller.submission, media: controller.media, patch: controller.patchJob });
        this.#menu = new JobMenuController(controller.host, {
            jobs: controller.jobs,
            actions: this.jobActions,
            recipe: this.#recipe,
            media: controller.media,
            compare: (job, index, trigger) => this.viewer.open(job, index, trigger, true),
            handoff: (job, index, mode) => {
                if (mode === 'edit') controller.handoff.editOutput(job, index);
                else controller.handoff.upscaleOutput(job, index);
            },
            delete: (trigger) => {
                const batch = this.jobActions.batchOf(trigger);
                this.#menu.close();
                if (batch !== null) controller.deletion.request(() => stageBatchJobs(controller.host.state, batch), trigger);
            },
            rename: (jobs, trigger) => controller.rename.start(jobs, trigger)
        });
        controller.views.onRender((view) => {
            this.#menu.close();
            if (view !== 'results') this.viewer.cancelTileOpen();
        });
        controller.onAccessChanged(() => {
            this.#menu.syncCancellationAccess();
            this.configuration.syncAccess();
        });
        controller.onForget((job) => {
            this.#menu.forget(job);
            if (job.taskId === null) return;
            this.viewer.forget(job.taskId);
            controller.inputs.removeOutputs(job.taskId);
        });
        this.#drag = new ComposerDragController(controller.host, { jobs: controller.jobs, inputs: controller.inputs, handoff: controller.handoff });
        this.viewer = new ViewerController(controller.host, { jobs: controller.jobs, media: controller.media, missing: controller.markMissing, missingSource: (taskId, index) => controller.inputs.removeOutputs(taskId, index), edit: (job, index) => controller.handoff.editOutput(job, index), upscale: (job, index) => controller.handoff.upscaleOutput(job, index), useSeed: (job, seed) => this.#recipe.use(job, false, seed) });
        this.deepLinks = new DeepLinkController(controller, this.viewer);
    }

    bindInputs(signal: AbortSignal): void {
        const root = this.#controller.host.ui.section;
        root.addEventListener('input', (event) => this.#input(event), { signal });
        root.addEventListener('change', (event) => this.#change(event), { signal });
        root.addEventListener('keydown', (event) => this.#keydown(event), { signal });
        root.addEventListener('paste', (event) => this.#paste(event), { signal });
        this.#drag.attach(signal);
    }

    #chips(event: Event, action: StudioActionId): boolean {
        const { input } = this.#controller;
        const root = this.#controller.host.ui.section;
        if (action === STUDIO_ACTIONS.sizeChoice) return handleChoiceChipEvent(event, root, action, (value) => input.selectChoice('size', value), { preventScroll: false });
        if (action === STUDIO_ACTIONS.countChoice) return handleChoiceChipEvent(event, root, action, (value) => input.selectChoice('count', value));
        if (action === STUDIO_ACTIONS.factorChoice) return handleChoiceChipEvent(event, root, action, (value) => input.selectChoice('factor', value));
        if (action === STUDIO_ACTIONS.outputChoice) return handleChoiceChipEvent(event, root, action, (value) => input.selectChoice('output', value));
        if (action === STUDIO_ACTIONS.mode) return handleSegmentedControlEvent(event, root, action, (value) => isStudioMode(value) && this.#controller.fields.setMode(value, event instanceof KeyboardEvent));
        if (action === STUDIO_ACTIONS.view) return handleSegmentedControlEvent(event, root, action, (value) => isStudioView(value) && this.#controller.views.set(value, event instanceof KeyboardEvent));
        return false;
    }

    handleAction(action: StudioActionId, element: HTMLElement, event: Event): void {
        if (this.#chips(event, action)) return;
        if (action !== STUDIO_ACTIONS.generate && element.getAttribute('aria-disabled') === 'true') return;
        this.#core(action, element, event);
    }

    #core(action: StudioActionId, element: HTMLElement, event: Event): void {
        const controller = this.#controller;
        const job = this.jobActions.jobOf(element);
        const batch = this.jobActions.batchOf(element);
        const outputIndex = job === null ? null : this.jobActions.outputIndexOf(element);
        const history = this.#historyJob(element);
        switch (action) {
            case STUDIO_ACTIONS.generate:
                controller.generate();
                return;
            case STUDIO_ACTIONS.clearComposer:
                if (!element.matches(':disabled')) this.#recipe.clearComposer();
                return;
            case STUDIO_ACTIONS.stopWaiting:
                if (!controller.bar.withdraw()) controller.submission.stopTranslation();
                return;
            case STUDIO_ACTIONS.viewResults:
                controller.views.set('results', true);
                controller.host.ui.stageScroll.closest('.studio-pane--results')?.scrollIntoView({ behavior: isReducedAnimationScope(element) ? 'auto' : 'smooth', block: 'start' });
                return;
            case STUDIO_ACTIONS.toggleAdvanced:
                controller.advanced.toggle();
                return;
            case STUDIO_ACTIONS.resetAdvanced:
                controller.advanced.reset();
                return;
            case STUDIO_ACTIONS.editResolution:
                controller.input.toggleResolution();
                return;
            case STUDIO_ACTIONS.swapSize:
                controller.input.swapSize();
                return;
            case STUDIO_ACTIONS.configuration:
                this.configuration.open();
                return;
            case STUDIO_ACTIONS.savedPrompts:
                this.#openSavedPrompts();
                return;
            case STUDIO_ACTIONS.example:
                controller.applyExample(element.dataset['suggestionId'] ?? '');
                return;
            case STUDIO_ACTIONS.reloadCatalog:
                controller.reloadCatalog();
                return;
            case STUDIO_ACTIONS.jobMenu:
            case STUDIO_ACTIONS.outputMenu: {
                const index = action === STUDIO_ACTIONS.outputMenu ? outputIndex : (batch?.outputIndex ?? null);
                if (batch !== null && (action === STUDIO_ACTIONS.jobMenu || index !== null)) this.#menu.open(job === null ? stageBatchJobs(controller.host.state, batch) : [job], element, index);
                return;
            }
            case STUDIO_ACTIONS.removeOutput:
                if (job !== null && batch !== null) this.jobActions.placeImage(element, job, batch, false);
                return;
            case STUDIO_ACTIONS.deleteRejectedJob:
                if (job !== null && batch !== null) this.jobActions.deleteRejectedJob(element, job, batch);
                return;
            case STUDIO_ACTIONS.cancelOutputTask:
                if (job !== null && batch !== null) this.jobActions.cancelOutputTask(element, job, batch);
                return;
            case STUDIO_ACTIONS.jobMenuItem: {
                const command = element.dataset['menuCommand'] ?? '';
                if (history !== null) this.#menu.activateHistory(command, history, element);
                else this.#menu.activate(command);
                return;
            }
            case STUDIO_ACTIONS.closeJob:
                this.#menu.close();
                if (batch !== null) this.jobActions.close(batch, event instanceof MouseEvent ? event.detail === 0 : true);
                return;
            case STUDIO_ACTIONS.useHistorySettings:
            case STUDIO_ACTIONS.historyVariations: {
                const target = job ?? history;
                if (target !== null) this.#recipe.use(target, action === STUDIO_ACTIONS.historyVariations);
                return;
            }
            case STUDIO_ACTIONS.renameJob:
                if (batch !== null) controller.rename.start(stageBatchJobs(controller.host.state, batch), element);
                return;
            case STUDIO_ACTIONS.renameHistory: {
                const target = job ?? history;
                const trigger = element.closest('.round-action-menu')?.firstElementChild;
                if (target !== null) controller.rename.start([target], trigger instanceof HTMLElement ? trigger : element);
                return;
            }
            case STUDIO_ACTIONS.cancelRename:
                controller.rename.cancel(element);
                return;
            case STUDIO_ACTIONS.saveTitle:
                controller.rename.save(element);
                return;
            case STUDIO_ACTIONS.cancelJob:
                if (batch !== null) this.jobActions.cancelBatch(batch);
                return;
            case STUDIO_ACTIONS.deleteJob:
                this.#menu.close();
                if (batch !== null) controller.deletion.request(() => stageBatchJobs(controller.host.state, batch), element);
                return;
            case STUDIO_ACTIONS.deleteHistory:
                if (history !== null) controller.deletion.request(() => (controller.jobs.byTask(history.taskId ?? '') === history ? [history] : []), element);
                return;
            case STUDIO_ACTIONS.restoreResults:
                controller.recovery.restore();
                return;
            case STUDIO_ACTIONS.retryJob:
                if (job !== null) this.jobActions.retry(job);
                return;
            case STUDIO_ACTIONS.verifyJob:
                if (job !== null) this.jobActions.verify(job, element);
                return;
            case STUDIO_ACTIONS.refreshJob:
                if (job?.local?.error?.code === 'unknown') controller.submission.recover(job);
                else if (job?.taskId != null) {
                    job.recoveryFailed = false;
                    controller.patchJob(job);
                    controller.jobs.refresh(job.taskId);
                }
                return;
            case STUDIO_ACTIONS.retryLink:
                this.deepLinks.retry();
                return;
            case STUDIO_ACTIONS.outputsPrevious:
            case STUDIO_ACTIONS.outputsNext:
                if (job !== null) this.jobActions.page(job, action === STUDIO_ACTIONS.outputsNext, element);
                return;
            case STUDIO_ACTIONS.openOutput:
                if (job === null || outputIndex === null) return;
                if (element.dataset['loadOnly'] === 'true') controller.cards.loadDeferred(job, outputIndex);
                else this.viewer.open(job, outputIndex, element);
                return;
            case STUDIO_ACTIONS.downloadOutput:
                if (job !== null && outputIndex !== null && controller.host.state.access.readFiles) this.jobActions.download(job, outputIndex);
                return;
            case STUDIO_ACTIONS.openReference:
                this.viewer.openReference(this.#sourceId(element, false));
                return;
            case STUDIO_ACTIONS.openHistory:
                if (history !== null) controller.openHistory(history);
                return;
            case STUDIO_ACTIONS.cancelHistory:
                if (history !== null) this.jobActions.cancel(history);
                return;
            case STUDIO_ACTIONS.downloadHistory: {
                if (!controller.host.state.access.readFiles) return;
                const target = history;
                const index = target === null ? null : firstProducedIndex(target);
                if (target !== null && index !== null) this.jobActions.download(target, index);
                return;
            }
            case STUDIO_ACTIONS.historyLayout:
                controller.history.toggleLayout();
                return;
            case STUDIO_ACTIONS.historyMore:
                if (element.closest('.studio-history-back') !== null) controller.history.list.backward();
                else controller.history.list.forward();
                return;
            case STUDIO_ACTIONS.addReference:
            case STUDIO_ACTIONS.addUpscaleSource:
                this.#attachment.openImage(action === STUDIO_ACTIONS.addReference ? 'references' : 'source');
                return;
            case STUDIO_ACTIONS.paintMask:
                controller.inputs.paintMask(this.#attachment.openMask);
                return;
            case STUDIO_ACTIONS.removeMask:
                controller.inputs.removeMask();
                return;
            case STUDIO_ACTIONS.removeReference:
            case STUDIO_ACTIONS.removeSource:
                controller.inputs.remove(this.#sourceId(element, action === STUDIO_ACTIONS.removeSource));
                return;
            case STUDIO_ACTIONS.moveReferenceEarlier:
            case STUDIO_ACTIONS.moveReferenceLater:
                controller.inputs.move(this.#sourceId(element, false), action === STUDIO_ACTIONS.moveReferenceEarlier ? -1 : 1);
                return;
            case STUDIO_ACTIONS.retryUpload:
                controller.inputs.retry(this.#sourceId(element, false));
                return;
        }
    }

    #sourceId(element: HTMLElement, source: boolean): string {
        if (source) return this.#controller.host.state.draft.upscale.source?.id ?? '';
        const reference = element.closest('[data-reference]');
        return reference instanceof HTMLElement ? (reference.dataset['reference'] ?? '') : (this.#controller.host.state.draft.upscale.source?.id ?? '');
    }

    #historyJob(element: HTMLElement): StudioJob | null {
        const row = element.closest('[data-history]');
        return row instanceof HTMLElement ? this.#controller.jobs.byTask(row.dataset['history'] ?? '') : null;
    }

    #input(event: Event): void {
        const target = event.target;
        if (!(target instanceof HTMLElement)) return;
        if (target === this.#controller.host.ui.searchInput) {
            if (event instanceof InputEvent && event.isComposing) return;
            if (this.#controller.host.state.view !== 'history') this.#controller.views.set('history');
            this.#controller.history.search(this.#controller.host.ui.searchInput.value);
            return;
        }
        if (this.#controller.input.handleInput(target) || this.#controller.advanced.handleInput(target)) this.#controller.bar.withdraw();
    }

    #change(event: Event): void {
        const target = event.target;
        if (!(target instanceof HTMLElement)) return;
        if (target instanceof HTMLSelectElement && target.dataset['historyFilter'] !== undefined) {
            this.#controller.history.setFilter(target.dataset['historyFilter'], target.value);
            return;
        }
        if (this.#controller.input.handleChange(target)) return;
        this.#controller.advanced.handleChange(target);
    }

    #keydown(event: Event): void {
        if (!(event instanceof KeyboardEvent)) return;
        const target = event.target;
        if (target instanceof HTMLElement && target.dataset['action'] !== undefined && isStudioActionId(target.dataset['action']) && this.#chips(event, target.dataset['action'])) return;
        if (!isGenerateShortcut(event, this.#controller.host.state.preferences.enterGenerates)) return;
        event.preventDefault();
        this.#controller.generate();
    }

    #paste(event: Event): void {
        if (!(event instanceof ClipboardEvent)) return;
        const files = Array.from(event.clipboardData?.files ?? []).filter((file) => file.type.startsWith('image/'));
        if (files.length === 0) return;
        event.preventDefault();
        this.#controller.inputs.add(files, this.#controller.host.state.mode === 'upscale' ? 'source' : 'references');
    }
}

export { isGenerateShortcut, StudioEventController };
