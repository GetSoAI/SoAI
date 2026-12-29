/* SoAI - Studio active tasks list, progress and cancellation [frontend/assets/ts/pages/studio/controllers/TasksController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { monotonicEpochMs } from '@core/time/clock.ts';
import { insertWithPresence, isPresenceExiting, removeWithPresence, resolveNextPresenceAnchor, setPresenceHidden } from '@core/animations/presence/public.ts';
import { syncStableCheckerboardClasses } from '@core/dom/checkerboardAssignment.ts';
import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import { i18n } from '@core/i18n/index.ts';
import { setSegmentedOptionHidden } from '@core/ui/controls/segmentedcontrol/view.ts';
import { COLLECTION_CARD_PROGRESS_PROPERTY, syncDeterminateProgress } from '@core/ui/progressWidths.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { isCancellable, jobMeta, jobTime } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioCatalog } from '@pages/studio/contracts/catalogDomain.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { isJobActive } from '@pages/studio/mappers/jobStatusDomain.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { syncStudioCountBadge } from '@pages/studio/rendering/composerElementsWidget.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { historyThumbIcon, historyThumbMarkup } from '@pages/studio/rendering/historyWidget.ts';
import { cancellationControlState, roundButton, statusBadge } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { patchJobRowDetails, renderJobRowDetails, renderJobRowTitle, statusFor } from '@pages/studio/rendering/jobListRowWidget.ts';
import { measuredOutputFraction, weightedProgressPercent } from '@pages/studio/state/inferenceProgressState.ts';

const ITEM_SELECTOR = ':scope > .studio-task-item:not([data-presence-state="exiting"])';
const INDETERMINATE_CLASS = 'ui-operation-progress--indeterminate';

const isActiveTask = (job: StudioJob): boolean => job.taskId !== null && job.task !== null && isJobActive(job);

const aggregateTaskProgress = (jobs: Iterable<StudioJob>): { active: boolean; percent: number | null } => {
    let count = 0;
    let measured = 0;
    let total = 0;
    let settled = 0;
    let inferred = 0;
    for (const job of jobs) {
        if (!isActiveTask(job)) continue;
        count += 1;
        const task = job.task;
        if (task === null || task.imageUnavailable) continue;
        measured += 1;
        total += task.outputProgress?.total ?? task.outputCount;
        const done = task.outputProgress?.settled ?? task.outputs.filter((output) => output.type === 'failed' || output.type === 'blocked' || (output.type === 'produced' && output.publication === 'saved')).length;
        settled += done;
        inferred += measuredOutputFraction(job, done);
    }
    return { active: count > 0, percent: measured === count && total > 0 ? weightedProgressPercent(settled, inferred, total) : null };
};

const taskProgressPercent = (job: StudioJob): number | null => {
    const task = job.task;
    if (task === null || task.imageUnavailable) return null;
    const total = task.outputProgress?.total ?? task.outputCount;
    const settled = task.outputProgress?.settled ?? 0;
    const inferred = measuredOutputFraction(job, settled);
    return total > 0 && (inferred > 0 || (total > 1 && settled > 0)) ? weightedProgressPercent(settled, inferred, total) : null;
};

const renderTaskCancel = (job: StudioJob, canCancel: boolean): TrustedHtml => roundButton('delete', 'close', i18n.t('studio.job.cancel'), STUDIO_ACTIONS.cancelHistory, { attributes: uiAttributes(cancellationControlState(canCancel, isCancellable(job))) });

const renderTaskItem = (job: StudioJob, catalog: StudioCatalog | null, nowMs: number, canCancel: boolean): TrustedHtml => {
    const status = statusFor(job);
    return uiHtml`<div class="studio-history-item studio-task-item" role="listitem" data-history="${uiAttr(job.taskId ?? '')}" data-presence data-presence-atomic>
        <div class="studio-history-thumb">${historyThumbMarkup(historyThumbIcon(job))}</div>
        <div class="studio-history-item-body">
            ${renderJobRowTitle(job, false)}
            ${renderJobRowDetails(jobMeta(job, catalog), uiHtml`<span data-studio-ref="time">${jobTime(job, nowMs)}</span>`)}
            <div class="studio-task-progress ui-operation-progress--indeterminate" data-studio-ref="progress"><div class="ui-operation-progress__bar progress-bar progress-bar--continuous" role="progressbar" aria-label="${uiAttr(status.label)}" aria-valuemin="0" aria-valuemax="100"><div class="ui-operation-progress__fill progress-fill"></div></div></div>
        </div>
        ${statusBadge(status.label, status.tone, status.done)}
        <div class="ui-collection-list__actions studio-history-actions" data-studio-ref="actions">${renderTaskCancel(job, canCancel)}</div>
    </div>`;
};

const createdAt = (job: StudioJob): number => job.task?.createdAtMs ?? 0;

class TasksController {
    readonly #host: StudioPageHost;
    readonly #syncClock: () => void;
    readonly #rows = new Map<string, HTMLElement>();
    readonly #pendingProgress = new Set<StudioJob>();
    #rendered = false;
    #scheduled = false;

    constructor(host: StudioPageHost, syncClock: () => void) {
        this.#host = host;
        this.#syncClock = syncClock;
    }

    get #list(): HTMLElement {
        return this.#host.ui.tasks;
    }

    #active(): StudioJob[] {
        const jobs: StudioJob[] = [];
        for (const job of this.#host.state.jobs.values()) if (isActiveTask(job)) jobs.push(job);
        return jobs.sort((first, second) => createdAt(second) - createdAt(first));
    }

    #items(): HTMLElement[] {
        return dom.resolveAll(ITEM_SELECTOR, this.#list).filter((node): node is HTMLElement => node instanceof HTMLElement);
    }

    render(): void {
        this.sync(false);
        this.#rendered = true;
    }

    viewChanged(): void {
        if (this.#host.state.view === 'tasks') this.sync(false);
        else this.#syncTab(this.#active().length, this.#rendered);
    }

    #syncTab(count: number, animate: boolean): void {
        const control = optionalStudioChild(this.#host.ui.section, '[data-segmented="view"]', HTMLElement);
        if (control !== null) setSegmentedOptionHidden(control, 'tasks', count === 0 && this.#host.state.view !== 'tasks', animate);
    }

    track(job: StudioJob): void {
        const id = job.taskId;
        const row = id === null ? undefined : this.#rows.get(id);
        const active = isActiveTask(job);
        if (active && row !== undefined) {
            this.#patch(row, job, monotonicEpochMs());
            this.#syncProgress(row, job);
            return;
        }
        if (active === (row !== undefined) || this.#scheduled) return;
        this.#scheduled = true;
        this.#host.setTimer(() => {
            this.#scheduled = false;
            this.sync();
        }, 0);
    }

    sync(animate = this.#host.state.view === 'tasks'): void {
        const list = this.#list;
        const jobs = this.#active();
        const wanted = new Set(jobs.flatMap((job) => (job.taskId === null ? [] : [job.taskId])));
        for (const [id, row] of this.#rows) {
            if (wanted.has(id)) continue;
            this.#rows.delete(id);
            if (row.contains(this.#host.documentRef.activeElement)) optionalStudioChild(this.#host.ui.section, '#studio-view-tasks', HTMLElement)?.focus({ preventScroll: true });
            if (animate) removeWithPresence(row);
            else row.remove();
        }
        const now = monotonicEpochMs();
        const first = list.firstElementChild;
        let anchor = first instanceof HTMLElement && isPresenceExiting(first) ? resolveNextPresenceAnchor(first) : first;
        for (const job of jobs) {
            const id = job.taskId ?? '';
            const known = this.#rows.get(id);
            const exiting = known === undefined ? optionalStudioChild(list, `:scope > [data-history="${CSS.escape(id)}"][data-presence-state="exiting"]`, HTMLElement) : null;
            const row = known ?? exiting ?? requireSingleRootElement({ documentRef: this.#host.documentRef, html: renderTaskItem(job, this.#host.state.catalog, now, this.#host.state.access.rename) });
            if (known === undefined) {
                this.#rows.set(id, row);
                insertWithPresence(list, row, anchor, animate);
            }
            if (known !== undefined || exiting !== null) {
                this.#patch(row, job, now);
                if (anchor !== row) list.insertBefore(row, anchor);
            }
            this.#syncProgress(row, job);
            anchor = resolveNextPresenceAnchor(row);
        }
        this.#syncEmpty(jobs.length === 0, animate);
        syncStableCheckerboardClasses(this.#items());
        this.#syncCount(jobs.length);
        this.#syncTab(jobs.length, this.#rendered);
        this.#syncClock();
    }

    syncAggregateProgress(): void {
        const { activityLine } = this.#host.ui;
        const { active, percent } = aggregateTaskProgress(this.#host.state.jobs.values());
        if (percent !== null) {
            syncDeterminateProgress({ fillElement: activityLine, progress: percent, progressbarElement: activityLine, widthProperty: COLLECTION_CARD_PROGRESS_PROPERTY, colorize: true });
        } else if (active || !activityLine.hidden) {
            syncAttributeValue(activityLine, 'aria-valuenow', null);
            dom.setStyle(activityLine, COLLECTION_CARD_PROGRESS_PROPERTY, null);
            dom.setStyle(activityLine, '--soai-progress-color', null);
        }
        setPresenceHidden(activityLine, !active, { visualOnly: true });
    }

    trackProgress(job: StudioJob): void {
        const scheduled = this.#pendingProgress.size > 0;
        this.#pendingProgress.add(job);
        if (scheduled) return;
        this.#host.frame(() => {
            for (const current of this.#pendingProgress) {
                const row = current.taskId === null ? undefined : this.#rows.get(current.taskId);
                if (row !== undefined && isActiveTask(current)) this.#syncProgress(row, current);
            }
            this.#pendingProgress.clear();
            this.syncAggregateProgress();
        });
    }

    #patch(row: HTMLElement, job: StudioJob, now: number): void {
        patchJobRowDetails(row, job, jobMeta(job, this.#host.state.catalog));
        this.#syncTime(row, job, now);
        this.#syncCancellation(row, job);
    }

    syncAccess(): void {
        for (const job of this.#host.state.jobs.values()) {
            const row = job.taskId === null ? undefined : this.#rows.get(job.taskId);
            if (row !== undefined) this.#syncCancellation(row, job);
        }
    }

    #syncCancellation(row: HTMLElement, job: StudioJob): void {
        const cancel = optionalStudioChild(row, `[data-action="${STUDIO_ACTIONS.cancelHistory}"]`, HTMLButtonElement);
        if (cancel === null) return;
        const { disabled, 'aria-description': description } = cancellationControlState(this.#host.state.access.rename, isCancellable(job));
        syncAttributeValue(cancel, 'aria-description', description);
        if (cancel.disabled === disabled) return;
        const focused = cancel === this.#host.documentRef.activeElement;
        cancel.disabled = disabled;
        if (disabled && focused) optionalStudioChild(this.#host.ui.section, '#studio-view-tasks', HTMLElement)?.focus({ preventScroll: true });
    }

    #syncTime(row: HTMLElement, job: StudioJob, now: number): void {
        const time = studioRef(row, 'time');
        const text = jobTime(job, now);
        if (time !== null) syncTextContent(time, text);
    }

    #syncProgress(row: HTMLElement, job: StudioJob): void {
        const host = studioRef(row, 'progress');
        const bar = host === null ? null : optionalStudioChild(host, '[role="progressbar"]', HTMLElement);
        const fill = bar === null ? null : optionalStudioChild(bar, '.progress-fill', HTMLElement);
        if (host === null || bar === null || fill === null) return;
        const label = statusFor(job).label;
        if (bar.getAttribute('aria-label') !== label) bar.setAttribute('aria-label', label);
        const percent = taskProgressPercent(job);
        host.classList.toggle(INDETERMINATE_CLASS, percent === null);
        if (percent === null) {
            dom.setStyle(fill, 'width', null);
            dom.setStyle(fill, '--soai-progress-color', null);
            bar.removeAttribute('aria-valuenow');
            return;
        }
        syncDeterminateProgress({ fillElement: fill, progress: percent, progressbarElement: bar, colorize: true });
    }

    #syncEmpty(empty: boolean, animate: boolean): void {
        const current = optionalStudioChild(this.#list, ':scope > .studio-history-empty', HTMLElement);
        if (!empty) {
            if (current === null || isPresenceExiting(current)) return;
            if (animate) removeWithPresence(current);
            else current.remove();
            return;
        }
        const node = current ?? requireSingleRootElement({ documentRef: this.#host.documentRef, html: uiHtml`<div class="ui-empty-state--simple studio-history-empty" data-presence>${i18n.t('studio.tasks.empty')}</div>` });
        insertWithPresence(this.#list, node, null, animate);
    }

    #syncCount(count: number): void {
        const badge = this.#host.ui.tasksCount;
        const label = i18n.plural('studio.tasks.count', count, { count: i18n.formatNumber(count) });
        syncAttributeValue(badge, 'aria-label', label);
        const tab = badge.closest('button');
        const animate = this.#rendered && (count > 0 || this.#host.state.view === 'tasks') && tab !== null && !tab.hidden && !isPresenceExiting(tab);
        syncStudioCountBadge(badge, count, animate);
    }

    wantsClock(): boolean {
        return this.#rows.size > 0;
    }

    updateClock(now: number): void {
        for (const job of this.#active()) {
            const row = job.taskId === null ? undefined : this.#rows.get(job.taskId);
            if (row !== undefined) this.#syncTime(row, job, now);
        }
    }

    dispose(): void {
        this.#rows.clear();
        this.#pendingProgress.clear();
    }
}

export { aggregateTaskProgress, taskProgressPercent, TasksController };
