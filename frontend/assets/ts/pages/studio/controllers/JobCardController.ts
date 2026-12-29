/* SoAI - Studio Results batch rows with in-place patching [frontend/assets/ts/pages/studio/controllers/JobCardController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { monotonicEpochMs } from '@core/time/clock.ts';
import { insertWithPresence, isPresenceExiting, removeWithPresence } from '@core/animations/presence/public.ts';
import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { reconcileChildNodes, reconcileRepeatedElementChildrenFromTrustedHtml } from '@core/dom/childNodeReconciliation.ts';
import { dom } from '@core/dom/dom.ts';
import { patchOrderedChildren } from '@core/dom/orderedChildPatching.ts';
import { syncAttributeValue, syncElementShell, syncTextContent } from '@core/dom/patching.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml } from '@core/security/uiHtml.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob, StudioStageBatch } from '@pages/studio/contracts/sessionDomain.ts';
import { OutputTilesController } from '@pages/studio/controllers/OutputTilesController.ts';
import { batchSlots, batchTime } from '@pages/studio/mappers/batchDomain.ts';
import { isCancellable, isStudioOutputAvailableForHandoff, outputSize, tileState } from '@pages/studio/mappers/jobPresentationDomain.ts';
import type { StudioStatus } from '@pages/studio/mappers/jobStatusDomain.ts';
import { patchStudioControls } from '@pages/studio/rendering/keyedControlsWidget.ts';
import { morphStudioElements, updateStudioDisclosureText } from '@pages/studio/rendering/composerElementsWidget.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { replaceChildrenFromTrustedHtml, createHtmlFragment } from '@core/dom/html.ts';
import { optionalStudioChild, studioRef, syncStudioControlDisabled } from '@pages/studio/dom.ts';
import { presentBatch, renderBatchRow, renderStatus, renderTitleText, type StudioBatchPresentation } from '@pages/studio/rendering/jobCardWidget.ts';
import { commitAfterStudioExit } from '@pages/studio/services/exitMotionDomain.ts';
import type { StudioOutputMedia } from '@pages/studio/services/outputMediaManager.ts';
import { removedResultImages } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { stageBatchJobs, stageBatchOf } from '@pages/studio/state/stageBatchState.ts';

const PRESERVED_NOTICE_ATTRIBUTES = new Set(['data-presence-state', 'inert', 'open']);
const TILE_SELECTOR = ':scope > .studio-output';

interface JobCardHooks {
    readonly media: StudioOutputMedia;
    markMissing(job: StudioJob, index: number): void;
}

const elementChildren = (parent: ParentNode): HTMLElement[] => Array.from(parent.children).filter((node): node is HTMLElement => node instanceof HTMLElement);

const outputSlotKey = (job: string, index: number | string): string => `${job}\u0000${String(index)}`;
const tileKey = (element: HTMLElement): string | null => (element.dataset['job'] === undefined ? null : outputSlotKey(element.dataset['job'], element.dataset['output'] ?? ''));

class JobCardController {
    readonly #host: StudioPageHost;
    readonly #tiles: OutputTilesController;
    readonly #signatures = new WeakMap<HTMLElement, string>();
    readonly #renderedMarkup = new WeakMap<HTMLElement, string>();

    constructor(host: StudioPageHost, hooks: JobCardHooks) {
        this.#host = host;
        this.#tiles = new OutputTilesController(host, { media: hooks.media, job: (key) => host.state.jobs.get(key) ?? null, markMissing: hooks.markMissing });
    }

    #jobs(batch: StudioStageBatch): StudioJob[] {
        return stageBatchJobs(this.#host.state, batch);
    }

    #signature(presentation: StudioBatchPresentation): string {
        const { slots, buttons, notices, ...row } = presentation;
        const tiles = slots.map(({ job, index }) => {
            const tile = tileState(job, index, this.#host.state);
            const followUp = tile.kind === 'ready' ? tile.output.followUp : null;
            const size = outputSize(job, index, tile.kind === 'pending');
            return [job.key, index, tile.key, size.width, size.height, followUp?.state, followUp?.error?.message, isCancellable(job), isStudioOutputAvailableForHandoff(job, index)];
        });
        return JSON.stringify([row, buttons.map((button) => button.html), notices.html, tiles, this.#host.state.access.readFiles, this.#host.state.access.rename]);
    }

    render(batch: StudioStageBatch, eager = false): HTMLElement {
        const jobs = this.#jobs(batch);
        this.#tiles.measureDecodeBudget();
        const presentation = presentBatch(this.#host.state, jobs, batch.outputIndex);
        const row = requireSingleRootElement({ documentRef: this.#host.documentRef, html: renderBatchRow(batch.key, presentation, batchTime(jobs, monotonicEpochMs()), ({ job, index }) => this.#tiles.markup(job, index, eager, presentation.grouped)) });
        this.#signatures.set(row, this.#signature(presentation));
        const notices = studioRef(row, 'notices');
        if (notices !== null) this.#renderedMarkup.set(notices, presentation.notices.html);
        const buttons = studioRef(row, 'buttons');
        if (buttons !== null) this.#renderedMarkup.set(buttons, joinUiHtml(presentation.buttons).html);
        return row;
    }

    find(batchKey: string): HTMLElement | null {
        return optionalStudioChild(this.#host.ui.stage, `:scope > [data-batch="${CSS.escape(batchKey)}"]`, HTMLElement);
    }

    findForJob(jobKey: string): HTMLElement | null {
        const batch = stageBatchOf(this.#host.state.stage, jobKey);
        return batch === null ? null : this.find(batch.key);
    }

    tick(batch: StudioStageBatch, row: HTMLElement, nowMs: number): void {
        const time = studioRef(row, 'time');
        const text = batchTime(this.#jobs(batch), nowMs);
        if (time !== null) syncTextContent(time, text);
    }

    patch(batch: StudioStageBatch): void {
        const row = this.find(batch.key);
        const jobs = this.#jobs(batch);
        if (row === null || jobs.length === 0) return;
        const presentation = presentBatch(this.#host.state, jobs, batch.outputIndex);
        const { status, active, title, meta: metaText, buttons, notices, suppressed } = presentation;
        const signature = this.#signature(presentation);
        this.tick(batch, row, monotonicEpochMs());
        if (this.#signatures.get(row) === signature) return;
        this.#signatures.set(row, signature);
        row.hidden = suppressed;
        syncAttributeValue(row, 'data-status', status.key);
        syncAttributeValue(row, 'data-jobs', String(jobs.length));
        syncAttributeValue(row, 'data-run-active', active ? 'true' : null);
        this.#patchStatus(row, status);
        this.#patchTitle(row, title);
        const meta = studioRef(row, 'meta');
        updateStudioDisclosureText(meta, metaText, !suppressed);
        this.#patchButtons(row, buttons);
        this.#patchNotices(row, notices);
        this.#patchOutputs(row, presentation);
    }

    rekey(previous: string, next: string): void {
        const row = this.findForJob(next);
        if (row === null) return;
        for (const element of dom.resolveAll(`[data-job="${CSS.escape(previous)}"]`, row)) {
            if (!(element instanceof HTMLElement)) continue;
            element.dataset['job'] = next;
            if (element.dataset['presenceKey'] === `job:${previous}`) element.dataset['presenceKey'] = `job:${next}`;
        }
    }

    #patchStatus(row: HTMLElement, status: StudioStatus): void {
        const node = studioRef(row, 'status');
        if (node === null) return;
        if (node.hidden !== (status.key === 'completed')) node.hidden = status.key === 'completed';
        if (!node.hidden) reconcileRepeatedElementChildrenFromTrustedHtml({ target: node, html: renderStatus(status) });
    }

    #patchTitle(row: HTMLElement, text: string): void {
        const title = studioRef(row, 'title');
        if (title === null) return;
        const placeholder = title.classList.contains('is-placeholder');
        if ((placeholder && text === '') || (!placeholder && title.textContent === text)) return;
        const commit = (value: string): void => {
            title.classList.toggle('is-placeholder', value === '');
            replaceChildrenFromTrustedHtml({ element: title, html: renderTitleText(value) });
        };
        replaceContentWithFade(title, text, commit, placeholder ? '' : title.textContent, placeholder);
    }

    #patchButtons(row: HTMLElement, markup: readonly TrustedHtml[]): void {
        const buttons = studioRef(row, 'buttons');
        if (buttons === null) return;
        const html = joinUiHtml(markup).html;
        if (this.#renderedMarkup.get(buttons) === html) return;
        this.#renderedMarkup.set(buttons, html);
        patchStudioControls(buttons, createHtmlFragment({ documentRef: this.#host.documentRef, html }).children, (existing, node) => {
            const disabledChanged = syncStudioControlDisabled(existing, node);
            const label = node.getAttribute('aria-label');
            if (label === null || existing.getAttribute('aria-label') === label) return disabledChanged;
            existing.setAttribute('aria-label', label);
            setTooltipText(existing, label);
            return true;
        });
    }

    #patchNotices(row: HTMLElement, markup: TrustedHtml): void {
        const notices = studioRef(row, 'notices');
        if (notices === null || this.#renderedMarkup.get(notices) === markup.html) return;
        this.#renderedMarkup.set(notices, markup.html);
        const active = this.#host.documentRef.activeElement;
        const focused = active instanceof HTMLElement && notices.contains(active) ? (active.dataset['action'] ?? null) : null;
        const next = elementChildren(createHtmlFragment({ documentRef: this.#host.documentRef, html: markup.html }));
        this.#reconcileKeyed(notices, next, true);
        if (focused === null || (active instanceof HTMLElement && active.isConnected && !active.matches(':disabled, [inert] *') && this.#host.documentRef.activeElement === active)) return;
        const target = optionalStudioChild(notices, `[data-action="${focused}"]:not(:disabled, [inert] *, details:not([open]) *)`, HTMLElement) ?? (active?.closest('.studio-job-output-navigation') ? optionalStudioChild(notices, '.studio-job-output-navigation > button:not(:disabled):not([inert] *)', HTMLElement) : null) ?? optionalStudioChild(notices, '.studio-job-issues > summary', HTMLElement);
        (target ?? optionalStudioChild(row, '.studio-job-close', HTMLElement))?.focus({ preventScroll: true });
    }

    #reconcileKeyed(container: HTMLElement, next: readonly HTMLElement[], nested: boolean): boolean {
        return patchOrderedChildren({
            existingParent: container,
            desiredChildren: next,
            resolveChildKey: (node) => node.dataset['presenceKey'] ?? null,
            insertChild: (parent, node, anchor) => {
                insertWithPresence(parent, node, anchor);
                return node;
            },
            patchChild: (target, source) => {
                const shellChanged = syncElementShell({ target, source, preservedAttributeNames: PRESERVED_NOTICE_ATTRIBUTES });
                const childrenChanged = nested ? this.#reconcileKeyed(target, elementChildren(source), false) : reconcileChildNodes(target, Array.from(source.childNodes));
                const exiting = isPresenceExiting(target);
                if (exiting) insertWithPresence(container, target);
                return shellChanged || childrenChanged || exiting;
            },
            removeChild: removeWithPresence,
            replaceUnsupportedChildren: () => {
                throw new Error('Studio job notices require stable, unique presence keys');
            }
        });
    }

    #patchOutputs(row: HTMLElement, presentation: StudioBatchPresentation): void {
        const outputs = studioRef(row, 'outputs');
        if (outputs === null) return;
        const wanted = new Set(presentation.slots.map(({ job, index }) => outputSlotKey(job.key, index)));
        const departing = elementChildren(outputs).filter((tile) => !wanted.has(tileKey(tile) ?? ''));
        commitAfterStudioExit(this.#host, outputs, presentation.hidden ? [] : departing, () => this.#commitOutputs(row, outputs, presentation));
    }

    #commitOutputs(row: HTMLElement, outputs: HTMLElement, { slots, compact: compactMode, hidden, grouped }: StudioBatchPresentation): void {
        this.#tiles.measureDecodeBudget();
        const wanted = slots.map(({ job, index }) => outputSlotKey(job.key, index));
        const current = elementChildren(outputs);
        const existing = new Map(current.map((tile) => [tileKey(tile), tile]));
        const count = String(Math.max(1, slots.length));
        const compact = String(compactMode);
        const membershipChanged = current.length !== wanted.length || current.some((tile, position) => tileKey(tile) !== wanted[position]);
        if (membershipChanged || outputs.dataset['compact'] !== compact || outputs.hidden !== hidden || outputs.dataset['count'] !== count) {
            const motion = !hidden && !outputs.hidden ? captureReorderMotion(outputs, tileKey, [], TILE_SELECTOR, true) : null;
            morphStudioElements([
                [
                    row,
                    () => {
                        const keep = new Set(wanted);
                        for (const tile of current) if (!keep.has(tileKey(tile) ?? '')) tile.remove();
                        let anchor: Element | null = null;
                        for (const { job, index } of [...slots].reverse()) {
                            const key = outputSlotKey(job.key, index);
                            const tile = existing.get(key) ?? this.#tiles.create(job, index, grouped);
                            existing.set(key, tile);
                            if (tile.parentElement !== outputs || tile.nextElementSibling !== anchor) outputs.insertBefore(tile, anchor);
                            anchor = tile;
                        }
                        outputs.dataset['count'] = count;
                        outputs.dataset['compact'] = compact;
                        outputs.hidden = hidden;
                    }
                ]
            ]);
            motion?.play();
        }
        for (const { job, index } of slots) {
            const slot = existing.get(outputSlotKey(job.key, index));
            if (slot !== undefined) this.#tiles.patch(row, slot, job, index, grouped);
        }
        this.#tiles.load(row);
    }

    loadDeferred(job: StudioJob, index: number): void {
        const standalone = removedResultImages(this.#host.state, job.key).get(index);
        const row = standalone == null ? this.findForJob(job.key) : this.find(standalone.key);
        const outputs = row === null ? null : studioRef(row, 'outputs');
        const slot = outputs === null ? null : this.#tiles.find(outputs, job, index);
        if (row !== null && slot !== null) this.#tiles.loadDeferred(row, slot, job, index);
    }

    loadVisibleOutputs(row: HTMLElement): void {
        this.#tiles.load(row);
    }

    setOutputsVisible(visible: boolean): void {
        this.#tiles.setVisible(visible);
    }

    loadDeferredJob(job: StudioJob): void {
        const row = this.findForJob(job.key);
        const outputs = row === null ? null : studioRef(row, 'outputs');
        if (row === null || outputs === null) return;
        for (const { job: member, index } of batchSlots(this.#host.state, [job])) {
            const slot = this.#tiles.find(outputs, member, index);
            if (slot !== null && optionalStudioChild(slot, '[data-load-only]', HTMLElement) !== null) this.#tiles.loadDeferred(row, slot, member, index, false);
        }
    }
}

export { JobCardController };
