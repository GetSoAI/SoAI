/* SoAI - Inline Studio job title editing [frontend/assets/ts/pages/studio/controllers/JobRenameController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence } from '@core/animations/presence/public.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import { APIError } from '@core/apiError.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { InlineTextEditController } from '@core/ui/inlineedit/controller.ts';
import { STUDIO_BATCH_LIMIT } from '@core/api/contracts/studioDeletionContracts.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { isRenamable, jobTitle } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { collapseWhitespace } from '@core/primitives/text.ts';

const TITLE_LIMIT = 50;
const CONFLICT_STATUS = 409;

interface RenameSession {
    readonly jobs: readonly StudioJob[];
    readonly row: HTMLElement;
    readonly editor: InlineTextEditController;
    stop(): void;
    syncControls(): void;
}

class JobRenameController {
    readonly #host: StudioPageHost;
    readonly #jobs: JobsController;
    readonly #onRenamed: () => void;
    #session: RenameSession | null = null;

    constructor(host: StudioPageHost, jobs: JobsController, onRenamed: () => void) {
        this.#host = host;
        this.#jobs = jobs;
        this.#onRenamed = onRenamed;
        host.signal().addEventListener('abort', () => this.#session?.stop(), { once: true });
    }

    start(jobs: readonly StudioJob[], trigger: HTMLElement): void {
        if (!this.#host.canMutate()) return;
        if (!this.#host.state.access.rename) {
            this.#host.feedback.warning(i18n.t('studio.blocking.notAllowed'));
            return;
        }
        const row = trigger.closest('[data-batch], [data-history]');
        const [job] = jobs;
        if (!(row instanceof HTMLElement) || job?.task == null || jobs.length > STUDIO_BATCH_LIMIT || !jobs.every(isRenamable)) return;
        if (this.#session?.row === row || this.#session?.editor.isPending) return;
        this.#session?.stop();
        const title = studioRef(row, 'title');
        const saveButton = optionalStudioChild(row, `[data-action="${STUDIO_ACTIONS.saveTitle}"]`, HTMLButtonElement);
        const cancelButton = optionalStudioChild(row, `[data-action="${STUDIO_ACTIONS.cancelRename}"]`, HTMLButtonElement);
        if (title === null || saveButton === null || cancelButton === null) return;
        const anchor = title.closest('button') ?? title;
        const slot = anchor.parentElement;
        if (slot === null) return;
        const stack = studioRef(row, row.dataset['history'] !== undefined ? 'actions' : 'buttons');
        const replaced = stack === null ? (optionalStudioChild(row, `[data-action="${STUDIO_ACTIONS.downloadHistory}"]`, HTMLButtonElement) ?? optionalStudioChild(row, `[data-action="${STUDIO_ACTIONS.useHistorySettings}"]`, HTMLButtonElement)) : null;
        const previouslyHidden = replaced?.classList.contains('u-hidden') ?? false;
        const hiddenControls = new Map<HTMLElement, boolean>();
        const syncControls = (): void => {
            if (stack === null) return;
            for (const control of stack.children) {
                if (!(control instanceof HTMLElement) || control === trigger || control === saveButton || control === cancelButton) continue;
                if (!hiddenControls.has(control)) hiddenControls.set(control, control.classList.contains('u-hidden'));
                control.classList.add('u-hidden');
            }
        };
        const input = this.#host.documentRef.createElement('input');
        input.type = 'text';
        input.className = 'ui-inline-text-edit__input studio-title-input';
        input.dir = 'auto';
        input.maxLength = TITLE_LIMIT;
        input.autocomplete = 'off';
        input.spellcheck = false;
        input.setAttribute('aria-label', i18n.t('studio.job.rename'));
        const displayTitle = jobTitle(job).slice(0, TITLE_LIMIT);
        const revisions = jobs.map((member) => member.task?.titleRevision ?? 0);
        const stop = (): void => {
            if (this.#session?.row !== row) return;
            this.#session.editor.dispose();
            this.#session = null;
            anchor.inert = false;
            slot.removeAttribute('data-editing');
            for (const [control, hidden] of hiddenControls) control.classList.toggle('u-hidden', hidden);
            if (replaced !== null) replaced.classList.toggle('u-hidden', previouslyHidden);
            cancelButton.classList.add('u-hidden');
            removeWithPresence(input);
            saveButton.classList.add('u-hidden');
            trigger.classList.remove('u-hidden');
        };
        const editor = new InlineTextEditController({
            elements: { trigger, input, saveButton },
            readValue: () => displayTitle,
            normalizeValue: (value) => collapseWhitespace(value),
            save: async (value) => this.#save(jobs, value, revisions),
            handleSaveError: (error) => {
                input.setAttribute('aria-invalid', 'true');
                this.#host.feedback.handle(error, 'StudioRename');
            },
            isBlurPreserved: (event) => event.relatedTarget === cancelButton,
            onStateChange: () => {
                cancelButton.disabled = this.#session?.row === row && this.#session.editor.isPending;
                if (this.#session?.row !== row || this.#session.editor.isEditing) return;
                stop();
                if (row.isConnected && this.#host.isCurrent()) trigger.focus({ preventScroll: true });
            }
        });
        this.#session = { jobs, row, editor, stop, syncControls };
        input.dataset['presenceVisualOnly'] = '';
        insertWithPresence(slot, input);
        anchor.inert = true;
        slot.dataset['editing'] = 'true';
        replaced?.classList.add('u-hidden');
        syncControls();
        cancelButton.classList.remove('u-hidden');
        input.addEventListener('keydown', (event) => {
            if (!event.isComposing && editor.handleKeydown(event)) event.stopPropagation();
        });
        input.addEventListener('blur', (event) => editor.handleBlur(event));
        input.addEventListener('input', () => input.removeAttribute('aria-invalid'));
        editor.start();
    }

    update(job: StudioJob): void {
        const session = this.#session;
        if (session === null || !session.jobs.includes(job)) return;
        if (session.jobs.every(isRenamable)) {
            session.syncControls();
            return;
        }
        this.#release(session);
    }

    forget(job: StudioJob): void {
        const session = this.#session;
        if (session?.jobs.includes(job)) this.#release(session);
    }

    #release(session: RenameSession): void {
        const restoreFocus = session.row.contains(this.#host.documentRef.activeElement);
        session.stop();
        if (restoreFocus) optionalStudioChild(this.#host.ui.section, `#studio-view-${this.#host.state.view}`, HTMLElement)?.focus({ preventScroll: true });
    }

    cancel(control: HTMLElement): void {
        if (this.#session?.row.contains(control)) this.#session.editor.cancel();
    }

    save(control: HTMLElement): void {
        const session = this.#session;
        if (session?.row.contains(control)) this.#host.run('StudioRename', async () => void (await session.editor.save()));
    }

    async #save(jobs: readonly StudioJob[], value: string, revisions: readonly number[]): Promise<boolean> {
        if (!this.#host.canMutate() || !this.#host.state.access.rename) return false;
        if (value === '' || jobs.every((job) => jobTitle(job) === value) || !jobs.every(isRenamable)) return true;
        try {
            const edits = jobs.flatMap((job, index) => (job.taskId === null ? [] : [{ taskId: job.taskId, title: value, expectedRevision: revisions[index] ?? 0 }]));
            const [single] = edits;
            const written = edits.length === 1 && single !== undefined ? [{ taskId: single.taskId, ...(await this.#host.api.studio.rename(single.taskId, value, single.expectedRevision, { signal: this.#host.signal() })) }] : await this.#host.api.studio.editTitles(edits, { signal: this.#host.signal() });
            if (!this.#host.isCurrent()) return true;
            for (const updated of written) {
                const job = this.#jobs.byTask(updated.taskId);
                const current = job?.task ?? null;
                if (job !== null && current !== null && current.titleRevision <= updated.titleRevision) this.#jobs.apply(job, { ...current, title: updated.title, titleRevision: updated.titleRevision });
            }
            this.#onRenamed();
            return true;
        } catch (error) {
            if (!(error instanceof APIError) || error.status !== CONFLICT_STATUS) throw error;
            return this.#resolveConflict(jobs, error);
        }
    }

    async #resolveConflict(jobs: readonly StudioJob[], error: APIError): Promise<boolean> {
        await Promise.all(jobs.map(async (job) => await this.#jobs.load(job, true)));
        if (this.#host.isCurrent()) this.#host.feedback.handle(ensureError(error), 'StudioRename');
        return true;
    }
}

export { JobRenameController };
