/* SoAI - Studio results stage, batches, placeholder and activity [frontend/assets/ts/pages/studio/controllers/StageController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deferUntilPresenceExitsSettle, insertWithPresence, removeWithPresence, setPresenceHidden } from '@core/animations/presence/public.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { measureViewportBox } from '@core/layout/elementGeometry.ts';
import type { OverflowNavController } from '@core/ui/controls/OverflowNav.ts';
import { bindSuggestionCards } from '@core/ui/controls/suggestioncards/view.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob, StudioStageBatch } from '@pages/studio/contracts/sessionDomain.ts';
import type { JobCardController } from '@pages/studio/controllers/JobCardController.ts';
import { hasGroupedResultSlot, isResultGroupSuppressed } from '@pages/studio/mappers/batchDomain.ts';
import { isRemovableTile, outputAt, tileState } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { forgetResultImages, removedResultImages, setResultImagePlacement, standaloneResults } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { releaseResultOutput, retainResultOutput } from '@pages/studio/state/resultOutputRecordsDomain.ts';
import { isJobActive } from '@pages/studio/mappers/jobStatusDomain.ts';
import { syncStudioCountBadge } from '@pages/studio/rendering/composerElementsWidget.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { optionalStudioChild, requireStudioChild } from '@pages/studio/dom.ts';
import { placeholderKey, renderPlaceholderMarkup } from '@pages/studio/rendering/placeholderWidget.ts';
import { STUDIO_RESULTS_LIMIT } from '@pages/studio/state/resultsSession.ts';
import { acceptsStageJob, createStageBatch, followUpSlot, stageBatchJobs, stageBatchOf, stageJobKeys } from '@pages/studio/state/stageBatchState.ts';

const MAX_STAGE = 12;
const ROW_SELECTOR = ':scope > .studio-job-row';

interface StageHooks {
    readonly cards: JobCardController;
    showResults(focus: boolean): void;
    persist(): void;
    syncClock(): void;
}

interface StageShowOptions {
    readonly scroll?: boolean;
    readonly focus?: boolean;
    readonly join?: boolean;
    readonly parent?: StudioJob | null;
}

class StageController {
    readonly #host: StudioPageHost;
    readonly #hooks: StageHooks;
    #placeholder: string | null = null;
    #carousel: OverflowNavController | null = null;
    #pageRevealed = false;

    constructor(host: StudioPageHost, hooks: StageHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    #renderable(batch: StudioStageBatch): boolean {
        return stageBatchJobs(this.#host.state, batch).length > 0;
    }

    afterPageReveal(): void {
        this.#pageRevealed = true;
        this.#bindCarousel();
        this.#loadVisibleOutputs();
    }

    viewChanged(): void {
        this.#hooks.cards.setOutputsVisible(this.#host.state.view === 'results');
        this.#disposeCarousel();
        this.#bindCarousel();
        this.#loadVisibleOutputs();
    }

    #loadVisibleOutputs(): void {
        const { state, ui } = this.#host;
        if (state.view !== 'results' || !this.#pageRevealed) return;
        for (const row of ui.stage.children) if (row instanceof HTMLElement && row.classList.contains('studio-job-row') && !row.inert) this.#hooks.cards.loadVisibleOutputs(row);
    }

    renderAll(): void {
        const stage = this.#host.ui.stage;
        this.renderPlaceholder(false);
        for (const batch of [...this.#host.state.stage, ...standaloneResults(this.#host.state)]) {
            if (!this.#renderable(batch)) continue;
            const row = this.#hooks.cards.render(batch);
            insertWithPresence(stage, row, null, false);
        }
        this.renderCount(false);
        this.#hooks.syncClock();
    }

    renderPlaceholder(animate = true): void {
        const { state, ui } = this.#host;
        const key = placeholderKey(state);
        if (!ui.restoreLoading.hidden && optionalStudioChild(ui.stage, ROW_SELECTOR, HTMLElement) !== null) ui.restoreLoading.hidden = true;
        if (this.#placeholder === key) return;
        setPresenceHidden(ui.viewResults, key !== 'none', { animate: animate && this.#pageRevealed });
        this.#disposeCarousel();
        const animateChange = animate && this.#pageRevealed && this.#placeholder !== null;
        this.#placeholder = key;
        const current = optionalStudioChild(ui.stage, ':scope > .studio-placeholder:not([data-presence-state="exiting"])', HTMLElement);
        if (current?.classList.contains('studio-placeholder--empty') && key !== 'none') {
            const previousSubtitle = requireStudioChild(current, '.studio-empty-subtitle', HTMLElement);
            const activeSubtitle = requireStudioChild(current, `[data-studio-empty-mode="${state.mode}"]`, HTMLElement);
            previousSubtitle.classList.remove('studio-empty-subtitle');
            previousSubtitle.inert = true;
            activeSubtitle.classList.add('studio-empty-subtitle');
            activeSubtitle.inert = false;
            const examples = requireStudioChild(current, '.studio-examples', HTMLElement);
            if (state.mode !== 'upscale') {
                const previousExamples = requireStudioChild(examples, '.studio-examples-set:not([inert])', HTMLElement);
                const activeExamples = requireStudioChild(examples, `[data-studio-example-mode="${state.mode}"]`, HTMLElement);
                examples.toggleAttribute('data-studio-examples-fade', !examples.inert);
                previousExamples.inert = true;
                activeExamples.inert = false;
            }
            examples.inert = state.mode === 'upscale';
            this.#bindCarousel();
            return;
        }
        const markup = renderPlaceholderMarkup(state);
        const next = markup === null ? null : requireSingleRootElement({ documentRef: this.#host.documentRef, html: markup });
        if (!animateChange) current?.remove();
        else if (current !== null) removeWithPresence(current);
        if (next === null) return;
        insertWithPresence(ui.stage, next, ui.stage.firstElementChild, animateChange);
        this.#bindCarousel();
    }

    #bindCarousel(): void {
        if (this.#carousel !== null || this.#host.state.view !== 'results' || this.#host.state.mode === 'upscale') return;
        const examples = optionalStudioChild(this.#host.ui.stage, '.studio-placeholder:not([data-presence-state="exiting"]) > .studio-examples', HTMLElement);
        if (examples === null) return;
        const activeExamples = requireStudioChild(examples, '.studio-examples-set:not([inert])', HTMLElement);
        this.#carousel = bindSuggestionCards(activeExamples, (target, type, listener, options) => this.#host.listen(target, type, listener, options), 'center');
    }

    #disposeCarousel(): void {
        this.#carousel?.dispose();
        this.#carousel = null;
    }

    show(job: StudioJob, options: StageShowOptions = {}): void {
        const { state } = this.#host;
        const scroll = options.scroll === true;
        const switchingPane = scroll && state.view !== 'results';
        let batch = stageBatchOf(state.stage, job.key);
        if (batch === null) {
            batch = this.#place(job, options.join === true, !switchingPane, options.parent ?? null);
            this.renderPlaceholder(!switchingPane);
            this.#trim(switchingPane);
            this.#hooks.persist();
            this.renderCount(true);
            this.#hooks.syncClock();
        }
        const row = this.#hooks.cards.find(batch.key);
        if (row !== null && !switchingPane && this.#pageRevealed) this.#hooks.cards.loadVisibleOutputs(row);
        if (!scroll) return;
        this.#hooks.showResults(options.focus === true);
        if (row === null) return;
        this.#reveal(row, switchingPane);
    }

    #place(job: StudioJob, join: boolean, animate: boolean, parent: StudioJob | null): StudioStageBatch {
        const { state, ui } = this.#host;
        const family = parent === null ? null : stageBatchOf(state.stage, parent.key);
        const slot = parent === null || family === null || this.#hooks.cards.find(family.key) === null ? null : followUpSlot(state, family, parent, job);
        if (family !== null && slot !== null) {
            family.jobs.splice(slot, 0, job.key);
            this.#hooks.cards.patch(family);
            return family;
        }
        const newest = state.stage[0];
        if (join && newest !== undefined && this.#hooks.cards.find(newest.key) !== null && acceptsStageJob(state, newest, job)) {
            newest.jobs.push(job.key);
            this.#hooks.cards.patch(newest);
            return newest;
        }
        const batch = createStageBatch([job.key]);
        state.stage = [batch, ...state.stage];
        insertWithPresence(ui.stage, this.#hooks.cards.render(batch, true), optionalStudioChild(ui.stage, ROW_SELECTOR, HTMLElement), animate);
        return batch;
    }

    #trim(instant: boolean): void {
        const state = this.#host.state;
        while (state.stage.length > MAX_STAGE || stageJobKeys(state.stage).length > STUDIO_RESULTS_LIMIT) {
            const oldest = [...state.stage].reverse().find((batch) => {
                const jobs = stageBatchJobs(state, batch);
                return jobs.length === batch.jobs.length && !jobs.some(isJobActive);
            });
            if (oldest === undefined) return;
            state.stage = state.stage.filter((batch) => batch !== oldest);
            const row = this.#hooks.cards.find(oldest.key);
            if (row !== null && instant) row.remove();
            else if (row !== null) removeWithPresence(row);
        }
    }

    placeImage(job: StudioJob, index: number, detach: boolean, source: StudioStageBatch): void {
        const { state, ui } = this.#host;
        const output = outputAt(job, index);
        if (job.taskId === null || state.jobs.get(job.key) !== job || !hasGroupedResultSlot(state, source, job, index)) return;
        const separable = output?.type === 'produced' && output.publication === 'saved' && output.availability !== 'missing' && output.availability !== 'replaced';
        if (detach ? !separable : !isRemovableTile(job, tileState(job, index, state))) return;
        const batch = detach ? { ...createStageBatch([job.key]), outputIndex: index } : null;
        if (batch !== null) retainResultOutput(job, index, output);
        setResultImagePlacement(state, job.key, index, batch);
        this.#hooks.cards.patch(source);
        this.renderPlaceholder();
        this.renderCount(true);
        const sourceRow = this.#hooks.cards.find(source.key);
        if (batch !== null) {
            const oldRows = standaloneResults(state).filter((row) => row !== batch);
            if (oldRows.length >= MAX_STAGE && oldRows[0] !== undefined) this.removeBatch(oldRows[0]);
            const row = this.#hooks.cards.render(batch);
            insertWithPresence(ui.stage, row, sourceRow === null ? ui.stage.firstElementChild : sourceRow.nextSibling);
            this.#hooks.showResults(false);
            this.#hooks.cards.loadVisibleOutputs(row);
            this.#reveal(row, false);
            optionalStudioChild(row, '.studio-output-open, .studio-job-close', HTMLElement)?.focus({ preventScroll: true });
        } else {
            const next = sourceRow === null || sourceRow.hidden ? null : (optionalStudioChild(sourceRow, '.studio-output:not([inert]) .studio-output-open', HTMLElement) ?? optionalStudioChild(sourceRow, '.studio-job-more', HTMLElement));
            (next ?? optionalStudioChild(ui.section, '#studio-view-results', HTMLElement))?.focus({ preventScroll: true });
        }
    }

    removeBatch(batch: StudioStageBatch): void {
        const state = this.#host.state;
        if (batch.outputIndex !== undefined) {
            const [job] = stageBatchJobs(state, batch);
            if (job === undefined || removedResultImages(state, job.key).get(batch.outputIndex) !== batch) return;
            releaseResultOutput(job, batch.outputIndex);
            setResultImagePlacement(state, job.key, batch.outputIndex, null);
        } else if (!state.stage.includes(batch)) return;
        state.stage = state.stage.filter((current) => current !== batch);
        this.#hooks.persist();
        const row = this.#hooks.cards.find(batch.key);
        if (row !== null) removeWithPresence(row);
        const refreshPlaceholder = (): void => {
            if (this.#host.isCurrent()) this.renderPlaceholder(true);
        };
        if (state.stage.length > 0 || row === null || !deferUntilPresenceExitsSettle(row, refreshPlaceholder)) refreshPlaceholder();
        this.renderCount(true);
        this.#hooks.syncClock();
    }

    #forgetPlacements(job: StudioJob): void {
        for (const row of standaloneResults(this.#host.state, job)) this.removeBatch(row);
        forgetResultImages(this.#host.state, job.key);
    }

    restoreGroup(job: StudioJob): void {
        if (removedResultImages(this.#host.state, job.key).size === 0) return;
        this.#forgetPlacements(job);
        const batch = stageBatchOf(this.#host.state.stage, job.key);
        if (batch === null) return;
        this.#hooks.cards.patch(batch);
        this.renderPlaceholder();
        this.renderCount(true);
    }

    removeJob(job: StudioJob): void {
        this.#forgetPlacements(job);
        const batch = stageBatchOf(this.#host.state.stage, job.key);
        if (batch === null) return;
        batch.jobs = batch.jobs.filter((key) => key !== job.key);
        if (batch.jobs.length === 0) {
            this.removeBatch(batch);
            return;
        }
        this.#hooks.persist();
        const row = this.#hooks.cards.find(batch.key);
        if (this.#renderable(batch)) this.#hooks.cards.patch(batch);
        else if (row !== null) removeWithPresence(row);
        this.#hooks.syncClock();
    }

    rekey(previous: string, next: string): void {
        const batch = stageBatchOf(this.#host.state.stage, previous);
        if (batch === null) return;
        batch.jobs = batch.jobs.map((key) => (key === previous ? next : key));
        this.#hooks.persist();
        this.#hooks.cards.rekey(previous, next);
    }

    restore(job: StudioJob): void {
        const { state, ui } = this.#host;
        const batch = stageBatchOf(state.stage, job.key);
        if (batch === null || this.#hooks.cards.find(batch.key) !== null) return;
        const following =
            state.stage
                .slice(state.stage.indexOf(batch) + 1)
                .map((candidate) => this.#hooks.cards.find(candidate.key))
                .find((row) => row !== null) ?? null;
        const row = this.#hooks.cards.render(batch);
        const visible = this.#pageRevealed && state.view === 'results';
        insertWithPresence(ui.stage, row, following, visible);
        this.renderPlaceholder(visible);
        if (visible) this.#hooks.cards.loadVisibleOutputs(row);
        this.#hooks.syncClock();
    }

    dropMissingRestoredJob(key: string): void {
        const { state } = this.#host;
        const batch = stageBatchOf(state.stage, key);
        if (batch === null) return;
        batch.jobs = batch.jobs.filter((current) => current !== key);
        if (batch.jobs.length === 0) state.stage = state.stage.filter((current) => current !== batch);
        else this.#hooks.cards.patch(batch);
        this.#hooks.persist();
        this.renderCount(false);
        this.renderPlaceholder(false);
    }

    #reveal(row: HTMLElement, instant: boolean): void {
        const scroller = this.#host.ui.stageScroll;
        const behavior = instant || isReducedAnimationScope(scroller) ? 'instant' : 'smooth';
        const view = this.#host.documentRef.defaultView;
        if (view !== null && view.getComputedStyle(scroller).overflowY === 'visible') {
            row.scrollIntoView({ block: 'start', behavior });
            return;
        }
        if (row === optionalStudioChild(this.#host.ui.stage, ROW_SELECTOR, HTMLElement)) {
            scroller.scrollTo({ top: 0, behavior });
            return;
        }
        const offset = measureViewportBox(row).top - measureViewportBox(scroller).top;
        scroller.scrollTo({ top: scroller.scrollTop + offset, behavior });
    }

    renderCount(animate: boolean): void {
        syncStudioCountBadge(this.#host.ui.stageCount, this.#host.state.stage.filter((batch) => !isResultGroupSuppressed(this.#host.state, stageBatchJobs(this.#host.state, batch))).length + standaloneResults(this.#host.state).length, animate);
    }

    wantsClock(): boolean {
        const { state } = this.#host;
        return state.stage.some((batch) => stageBatchJobs(state, batch).some(isJobActive));
    }

    updateClock(now: number): void {
        for (const batch of this.#host.state.stage) {
            if (!stageBatchJobs(this.#host.state, batch).some(isJobActive)) continue;
            const row = this.#hooks.cards.find(batch.key);
            if (row !== null) this.#hooks.cards.tick(batch, row, now);
        }
    }

    dispose(): void {
        this.#disposeCarousel();
    }
}

export { StageController };
