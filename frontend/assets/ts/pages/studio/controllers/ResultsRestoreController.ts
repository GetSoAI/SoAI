/* SoAI - Studio saved Results restoration [frontend/assets/ts/pages/studio/controllers/ResultsRestoreController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError } from '@core/apiError.ts';
import { insertWithPresence } from '@core/animations/presence/public.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import { collapseStudioDisclosure } from '@pages/studio/rendering/composerElementsWidget.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import type { StageController } from '@pages/studio/controllers/StageController.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { isTaskTerminal } from '@pages/studio/mappers/jobStatusDomain.ts';
import { isStudioResultId } from '@pages/studio/state/resultsSession.ts';
import { stageBatchOf, stageJobKeys } from '@pages/studio/state/stageBatchState.ts';
import { button } from '@pages/studio/rendering/studioMarkupDomain.ts';

const RESTORE_CONCURRENCY = 4;

class ResultsRestoreController {
    readonly #host: StudioPageHost;
    readonly #jobs: JobsController;
    readonly #stage: StageController;
    #restoring = false;

    constructor(host: StudioPageHost, jobs: JobsController, stage: StageController) {
        this.#host = host;
        this.#jobs = jobs;
        this.#stage = stage;
    }

    #staged(key: string): boolean {
        return stageBatchOf(this.#host.state.stage, key) !== null;
    }

    restore(): void {
        if (this.#restoring || !this.#host.isCurrent()) return;
        const { state, ui } = this.#host;
        const pending = stageJobKeys(state.stage).filter((key) => isStudioResultId(key) && this.#jobs.byKey(key)?.detail == null);
        collapseStudioDisclosure(ui.restoreHost);
        if (pending.length === 0) return;
        this.#restoring = true;
        ui.restoreLoading.hidden = optionalStudioChild(ui.stage, ':scope > .studio-job-row', HTMLElement) !== null;
        this.#host.run('StudioRestoreResults', async () => {
            try {
                for (let index = 0; index < pending.length && this.#host.isCurrent(); index += RESTORE_CONCURRENCY) {
                    const batch = pending.slice(index, index + RESTORE_CONCURRENCY);
                    await Promise.all(batch.map((key) => this.#restoreOne(key)));
                }
                if (!this.#host.isCurrent()) return;
                if (pending.some((key) => this.#staged(key) && this.#jobs.byKey(key)?.detail == null)) {
                    const warning = requireSingleRootElement({ documentRef: this.#host.documentRef, html: uiHtml`<div class="form-disclaimer form-disclaimer-warning studio-job-notice" data-presence-key="results-restore" data-has-action="true" role="status"><span>${i18n.t('studio.results.restoreFailed')}</span>${button(i18n.t('common.retry'), { action: STUDIO_ACTIONS.restoreResults, small: true, icon: 'refresh' })}</div>` });
                    insertWithPresence(ui.restoreHost, warning);
                }
            } finally {
                ui.restoreLoading.hidden = true;
                this.#restoring = false;
            }
        });
    }

    async #restoreOne(taskId: string): Promise<void> {
        let recordFound = false;
        const progressSession = this.#jobs.inferenceProgress.session;
        try {
            const record = await this.#host.api.studio.get(taskId, { signal: this.#host.signal() });
            recordFound = true;
            if (!this.#host.isCurrent() || !this.#staged(taskId)) return;
            if (record.taskId !== taskId) throw new Error('Studio restored an unexpected task identity');
            const read = { ...(await this.#jobs.readOutputPage(record, -1)), progressSession };
            if (!this.#host.isCurrent() || !this.#staged(taskId)) return;
            const existing = this.#jobs.byTask(taskId);
            const job = existing ?? this.#jobs.ensureForTask(record);
            if (job === null) return;
            if (existing === null || (job.detail === null && job.outputAfter === read.page.outputAfter)) this.#jobs.applyRead(job, read);
            else this.#jobs.inferenceProgress.snapshot(job, read.detail, progressSession);
            if (existing !== null) this.#stage.restore(existing);
            if (!isTaskTerminal(job.task) && this.#jobs.inferenceProgress.needsSnapshot(progressSession)) this.#jobs.refresh(taskId);
        } catch (error) {
            if (!this.#host.isCurrent()) return;
            if (!recordFound && error instanceof APIError && (error.status === 404 || error.status === 410) && this.#jobs.byTask(taskId) === null) {
                this.#jobs.removeTask(taskId);
                return;
            }
            this.#host.feedback.handle(ensureError(error), 'StudioRestoreResult', { severity: 'warn' });
        }
    }
}

export { ResultsRestoreController };
