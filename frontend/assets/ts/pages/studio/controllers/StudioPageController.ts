/* SoAI - Studio page orchestration across composer, jobs and views [frontend/assets/ts/pages/studio/controllers/StudioPageController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { sourceTaskId } from '@pages/studio/mappers/jobPresentationDomain.ts';
import type { StudioMutationReceipts } from '@pages/studio/state/mutationReceiptsState.ts';
import type { StreamActionResult } from '@core/realtime/streammanager/types.ts';
import { i18n } from '@core/i18n/index.ts';
import type { CatalogStore } from '@features/catalog/public.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob, StudioPreferences } from '@pages/studio/contracts/sessionDomain.ts';
import { CatalogController } from '@pages/studio/controllers/CatalogController.ts';
import { CreationDeletionController } from '@pages/studio/controllers/CreationDeletionController.ts';
import { ComposerAdvancedController } from '@pages/studio/controllers/ComposerAdvancedController.ts';
import { ComposerFieldsController } from '@pages/studio/controllers/ComposerFieldsController.ts';
import { ComposerInputController } from '@pages/studio/controllers/ComposerInputController.ts';
import { GenerateBarController } from '@pages/studio/controllers/GenerateBarController.ts';
import { HistoryController } from '@pages/studio/controllers/HistoryController.ts';
import { ImageHandoffController } from '@pages/studio/controllers/ImageHandoffController.ts';
import { ImageInputsController } from '@pages/studio/controllers/ImageInputsController.ts';
import { JobRenameController } from '@pages/studio/controllers/JobRenameController.ts';
import { JobCardController } from '@pages/studio/controllers/JobCardController.ts';
import { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { ResultsRestoreController } from '@pages/studio/controllers/ResultsRestoreController.ts';
import { StageController } from '@pages/studio/controllers/StageController.ts';
import { TasksController } from '@pages/studio/controllers/TasksController.ts';
import { SubmissionController } from '@pages/studio/controllers/SubmissionController.ts';
import { ViewController } from '@pages/studio/controllers/ViewController.ts';
import { isJobActive, terminalJobAnnouncement } from '@pages/studio/mappers/jobStatusDomain.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { exampleText } from '@pages/studio/rendering/placeholderWidget.ts';
import { rememberStudioMode } from '@pages/studio/state/preferencesState.ts';
import { removedResultImages, standaloneResults } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { readResultOutput } from '@pages/studio/services/resultOutputReadDomain.ts';
import { retainResultOutput } from '@pages/studio/state/resultOutputRecordsDomain.ts';
import { stageBatchOf } from '@pages/studio/state/stageBatchState.ts';
import type { StudioOutputMedia } from '@pages/studio/services/outputMediaManager.ts';
import { studioSetupSignature } from '@pages/studio/services/setupEnvironmentComposition.ts';

interface StudioPageControllerDependencies {
    readonly receipts: StudioMutationReceipts;
    trackTranslation(taskId: string): StreamActionResult;
    canSubmit(): boolean;
    readonly catalogStore: CatalogStore;
    readonly media: StudioOutputMedia;
    persistResults(): void;
}

class StudioPageController {
    readonly host: StudioPageHost;
    readonly catalog: CatalogController;
    readonly advanced: ComposerAdvancedController;
    readonly bar: GenerateBarController;
    readonly fields: ComposerFieldsController;
    readonly input: ComposerInputController;
    readonly cards: JobCardController;
    readonly stage: StageController;
    readonly jobs: JobsController;
    readonly rename: JobRenameController;
    readonly submission: SubmissionController;
    readonly views: ViewController;
    readonly history: HistoryController;
    readonly tasks: TasksController;
    readonly inputs: ImageInputsController;
    readonly handoff: ImageHandoffController;
    readonly media: StudioOutputMedia;
    readonly recovery: ResultsRestoreController;
    readonly deletion: CreationDeletionController;
    readonly #forgetListeners: ((job: StudioJob) => void)[] = [];
    readonly #catalogStore: CatalogStore;
    #setupSignature = '';
    #accessChanged: (() => void) | null = null;
    readonly #dirtyJobs = new Set<StudioJob>();
    #renderScheduled = false;
    #revealed = false;

    readonly patchJob = (job: StudioJob): void => {
        this.#dirtyJobs.add(job);
        if (this.#renderScheduled) return;
        this.#renderScheduled = true;
        this.host.frame(() => {
            this.#renderScheduled = false;
            const dirtyJobs = [...this.#dirtyJobs];
            this.#dirtyJobs.clear();
            const batches = new Set(dirtyJobs.flatMap((job) => [stageBatchOf(this.host.state.stage, job.key), ...standaloneResults(this.host.state, job)]));
            for (const dirtyJob of dirtyJobs) {
                if (this.jobs.byKey(dirtyJob.key) !== dirtyJob) continue;
                const parent = sourceTaskId(dirtyJob.detail);
                if (parent !== null) batches.add(stageBatchOf(this.host.state.stage, parent));
                if (dirtyJob.detail !== null) this.stage.restore(dirtyJob);
                this.history.track(dirtyJob);
                this.tasks.track(dirtyJob);
                this.rename.update(dirtyJob);
            }
            for (const batch of batches) if (batch !== null) this.cards.patch(batch);
            this.stage.renderPlaceholder(false);
            this.stage.renderCount(false);
            this.views.syncClock();
            this.tasks.syncAggregateProgress();
        });
    };

    readonly markMissing = (job: StudioJob, index: number): void => {
        if (job.taskId === null) return;
        this.inputs.removeOutputs(job.taskId, index);
        this.host.run('StudioOutputMissing', async (signal) => {
            const placement = removedResultImages(this.host.state, job.key).get(index);
            if (placement != null) {
                const output = await readResultOutput(this.host, this.jobs, job, index, signal, true);
                if (!signal.aborted && this.host.isCurrent() && removedResultImages(this.host.state, job.key).get(index) === placement) {
                    retainResultOutput(job, index, output);
                    this.patchJob(job);
                }
            }
            const read = await this.jobs.readDetail(job.taskId ?? '', job, true);
            if (read !== null) this.jobs.applyRead(job, read);
            if (index === 0) this.host.announce(i18n.t('studio.tile.missing'));
        });
    };

    readonly forgetJob = (job: StudioJob, focusOrigin: Element | null = null): void => {
        const { state, documentRef } = this.host;
        if (state.jobs.get(job.key) !== job) return;
        const taskId = job.taskId;
        const batch = stageBatchOf(state.stage, job.key);
        const active = documentRef.activeElement;
        const focused = active === null || active === documentRef.body ? focusOrigin : active;
        const owner = focused?.closest('[data-batch], [data-history]') ?? null;
        const restoreFocus = owner instanceof HTMLElement && ((taskId !== null && owner.dataset['history'] === taskId) || (batch !== null && batch.jobs.length === 1 && owner.dataset['batch'] === batch.key));
        for (const listener of this.#forgetListeners) listener(job);
        this.rename.forget(job);
        if (taskId !== null) {
            this.media.forget(taskId);
            this.history.forget(job);
        }
        this.stage.removeJob(job);
        state.jobs.delete(job.key);
        this.tasks.sync();
        this.tasks.syncAggregateProgress();
        if (restoreFocus) optionalStudioChild(this.host.ui.section, `#studio-view-${state.view}`, HTMLElement)?.focus({ preventScroll: true });
    };

    onForget(listener: (job: StudioJob) => void): void {
        this.#forgetListeners.push(listener);
    }

    onAccessChanged(listener: () => void): void {
        this.#accessChanged = listener;
    }

    constructor(host: StudioPageHost, dependencies: StudioPageControllerDependencies) {
        this.host = host;
        this.media = dependencies.media;
        this.#catalogStore = dependencies.catalogStore;
        this.catalog = new CatalogController(host);
        this.advanced = new ComposerAdvancedController(host, { renderBar: () => this.bar.render() });
        this.bar = new GenerateBarController(host, { revealed: () => this.#revealed, switching: () => this.fields.switching, seedPending: () => this.submission.seedPending, intaking: () => this.inputs.intaking, generate: () => host.run('StudioGenerate', async () => void (await this.submission.generate())) });
        this.fields = new ComposerFieldsController(host, { translation: () => this.catalog.translation, renderBar: () => this.bar.render(), renderResultsPlaceholder: () => this.stage.renderPlaceholder() });
        this.input = new ComposerInputController(host, { fields: this.fields, translation: () => this.catalog.translation, renderBar: () => this.bar.render() });
        this.cards = new JobCardController(host, { media: this.media, markMissing: this.markMissing });
        this.views = new ViewController(host, { results: () => this.stage, tasks: () => this.tasks });
        this.stage = new StageController(host, { cards: this.cards, showResults: (focus) => this.views.set('results', focus), persist: dependencies.persistResults, syncClock: this.views.syncClock });
        this.jobs = new JobsController(host, { patch: this.patchJob, progress: (job) => this.tasks.trackProgress(job), discovered: (job, parent) => this.#discovered(job, parent), terminal: (job) => this.#terminal(job), rekeyed: (previous, next) => this.stage.rekey(previous, next), missing: this.forgetJob, missingStaged: (taskId) => this.stage.dropMissingRestoredJob(taskId) });
        this.deletion = new CreationDeletionController(host, { receipts: dependencies.receipts, jobs: this.jobs });
        this.recovery = new ResultsRestoreController(host, this.jobs, this.stage);
        this.rename = new JobRenameController(host, this.jobs, () => this.history.reload());
        this.history = new HistoryController(host, { jobs: this.jobs });
        this.tasks = new TasksController(host, this.views.syncClock);
        this.inputs = new ImageInputsController(host, { fields: this.fields, renderBar: () => this.bar.render() });
        this.handoff = new ImageHandoffController(host, { inputs: this.inputs, jobs: this.jobs, media: this.media, fields: this.fields });
        this.views.onRender((view) => {
            dependencies.persistResults();
            this.stage.viewChanged();
            this.history.viewChanged(view === 'history');
            this.tasks.viewChanged();
        });
        this.submission = new SubmissionController(host, {
            jobs: this.jobs,
            receipts: dependencies.receipts,
            trackTranslation: dependencies.trackTranslation,
            canSubmit: dependencies.canSubmit,
            runtimeId: () => this.catalog.runtimeId,
            translationRuntimeId: () => this.catalog.translationRuntimeId,
            translationLabel: (id) => this.catalog.translation.models.find((model) => model.id === id)?.label ?? id,
            show: (job) => {
                this.stage.show(job, { scroll: true, join: true });
                this.jobs.prune();
            },
            remove: (job) => this.stage.removeJob(job),
            patch: this.patchJob,
            preparing: (text) => this.bar.setPreparing(text),
            seedPendingChanged: () => this.bar.render(),
            seedAdvanced: () => this.#syncSeedInput(),
            refreshCatalog: () => this.#refreshCatalog(host.signal())
        });
    }

    renderShell(): void {
        this.stage.renderAll();
        this.fields.syncModeSwitch();
        if (this.host.state.catalog === null) this.fields.renderLoading();
        else this.fields.renderFields();
        this.bar.render();
        this.history.renderCount();
        this.tasks.render();
        this.views.render();
        this.tasks.syncAggregateProgress();
    }

    activate(): void {
        this.#setupSignature = studioSetupSignature(this.#catalogStore);
        this.reloadCatalog();
    }

    readonly #renderAccess = (): void => {
        this.fields.refreshModelDependentFields(this.#revealed);
        this.history.list.syncActions();
        this.tasks.syncAccess();
        this.#accessChanged?.();
        for (const batch of [...this.host.state.stage, ...standaloneResults(this.host.state)]) this.cards.patch(batch);
    };

    #loadTranslation(): void {
        this.host.run('StudioTranslationLoad', async (signal) => {
            const load = this.catalog.loadTranslation(signal);
            this.bar.render();
            if (!(await load) || !this.host.isCurrent()) return;
            this.fields.refreshTranslation();
            this.bar.render();
        });
    }

    reconnect(): boolean {
        this.jobs.inferenceProgress.connect();
        if (!this.#revealed) return false;
        this.reconcile();
        if (this.host.state.catalogStatus === 'error') this.reloadCatalog();
        else {
            this.catalog.refreshAccess(this.#renderAccess);
            if (this.host.state.translationStatus === 'error') this.#loadTranslation();
        }
        return true;
    }

    reconcile(refreshHistory = true): void {
        if (refreshHistory) this.history.reload();
        this.jobs.reconcileKnown();
        this.recovery.restore();
        this.deletion.revealed();
        this.submission.recover();
    }

    afterPageReveal(): void {
        this.#revealed = true;
        this.reconcile(false);
        this.stage.afterPageReveal();
        this.history.pageRevealed();
    }

    reloadCatalog(): void {
        this.host.run('StudioCatalogReload', async (signal) => void (await this.#refreshCatalog(signal)));
        this.#loadTranslation();
        this.catalog.refreshAccess(this.#renderAccess);
    }

    async #refreshCatalog(signal: AbortSignal): Promise<string | null> {
        const loading = this.catalog.load(signal, () => {
            if (studioRef(this.host.ui.fields, 'composer-host') === null) {
                this.fields.renderFields(this.#revealed);
                this.bar.render();
            } else this.fields.refreshModelDependentFields(this.#revealed);
            for (const batch of [...this.host.state.stage, ...standaloneResults(this.host.state)]) this.cards.patch(batch);
        });
        this.bar.render();
        if (!(await loading) || signal.aborted || !this.host.isCurrent()) return null;
        return this.catalog.runtimeId;
    }

    environmentChanged(): void {
        const signature = studioSetupSignature(this.#catalogStore);
        if (signature === this.#setupSignature) return;
        this.#setupSignature = signature;
        this.reloadCatalog();
    }

    #discovered(job: StudioJob, parent: StudioJob | null): void {
        this.history.reload();
        const staged = parent !== null && stageBatchOf(this.host.state.stage, parent.key) !== null;
        if (job.task !== null && (isJobActive(job) || staged)) this.stage.show(job, { parent });
    }

    #terminal(job: StudioJob): void {
        this.host.announce(terminalJobAnnouncement(job));
        this.history.reload();
    }

    #syncSeedInput(): void {
        const input = optionalStudioChild(this.host.ui.fields, '#studio-seed', HTMLInputElement);
        if (input !== null) input.value = this.host.state.draft.seed;
    }

    preferencesChanged(previous: StudioPreferences, next: StudioPreferences): void {
        const { state, storage, ui } = this.host;
        ui.section.dataset['imageBackdrop'] = next.imageBackdrop;
        if (!previous.rememberMode && next.rememberMode) rememberStudioMode(storage, next, state.mode);
        if (previous.enterGenerates !== next.enterGenerates || previous.showClearButton !== next.showClearButton) this.bar.render();
        if (previous.showUpscaleOriginals === next.showUpscaleOriginals) return;
        for (const batch of state.stage) this.cards.patch(batch);
        this.history.reload();
    }

    applyExample(id: string): void {
        const state = this.host.state;
        const text = exampleText(state.mode, id);
        if (text === null) return;
        state.draftSequence.invalidate();
        state.draft.prompt = text;
        const prompt = optionalStudioChild(this.host.ui.fields, '#studio-prompt', HTMLTextAreaElement);
        if (prompt !== null) {
            prompt.value = text;
            prompt.focus({ preventScroll: false });
            prompt.setSelectionRange(text.length, text.length);
        }
        this.fields.syncPromptMeta();
        this.bar.render();
    }

    generate(): void {
        if (this.host.canMutate()) this.bar.request();
    }

    openHistory(job: StudioJob): void {
        this.stage.restoreGroup(job);
        this.stage.show(job, { scroll: true, focus: true });
        this.cards.loadDeferredJob(job);
        if (job.detail === null && job.taskId !== null) this.host.run('StudioHistoryOpen', async () => void (await this.jobs.load(job)));
    }

    dispose(): void {
        this.views.dispose();
        this.#dirtyJobs.clear();
        this.history.dispose();
        this.tasks.dispose();
        this.stage.dispose();
        this.fields.dispose();
    }
}
export { StudioPageController };
