/* SoAI - Studio job actions menu and job details [frontend/assets/ts/pages/studio/controllers/JobMenuController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { STUDIO_BATCH_LIMIT } from '@core/api/contracts/studioDeletionContracts.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { parseConversationId } from '@core/chat/conversationIdentifier.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { buildFileExplorerDeepLinkQuery, fileExplorerRevealTarget } from '@core/fileexplorerbrowser/deepLinks.ts';
import { i18n } from '@core/i18n/index.ts';
import { encodeCanvasImage } from '@core/media/canvasImageEncoding.ts';
import { refreshHeaderActionsLayout } from '@core/routing/pages/basepagelayout/dom.ts';
import { focusFirstPageActionsControl } from '@core/pageActionsMenuInteraction.ts';
import { PageActionsMenuManager } from '@core/pageActionsMenu.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml } from '@core/security/uiHtml.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import type { JobActionsController } from '@pages/studio/controllers/JobActionsController.ts';
import type { RecipeController } from '@pages/studio/controllers/RecipeController.ts';
import { batchSlots, isGroupedResult, type StudioBatchSlot } from '@pages/studio/mappers/batchDomain.ts';
import { showStudioJobDetails } from '@pages/studio/modals/jobDetailsDomain.ts';
import { historyImageCount } from '@pages/studio/mappers/historyPresentationDomain.ts';
import { areFilesAccessible, canCompareStudioOutput, canResolveStudioOutputForHandoff, isCancellable, isDeletionActive, isRenamable, isVisibleResultImage, jobOperation, outputAt, singleProducedIndex } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { isTaskTerminal } from '@pages/studio/mappers/jobStatusDomain.ts';
import { replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { cancellationControlState } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { renderJobDeletionCommand, renderJobMenuCommand } from '@pages/studio/rendering/jobMenuMarkupDomain.ts';
import { stageBatchJobs } from '@pages/studio/state/stageBatchState.ts';
import { optionalStudioChild, requireStudioChild } from '@pages/studio/dom.ts';
import type { StudioOutputMedia } from '@pages/studio/services/outputMediaManager.ts';

interface JobMenuDependencies {
    jobs: JobsController;
    actions: JobActionsController;
    recipe: RecipeController;
    media: StudioOutputMedia;
    handoff(job: StudioJob, index: number, mode: 'edit' | 'upscale'): void;
    compare(job: StudioJob, index: number, trigger?: HTMLElement): void;
    delete(trigger: HTMLElement): void;
    rename(jobs: readonly StudioJob[], trigger: HTMLElement): void;
}

class JobMenuController {
    readonly #host: StudioPageHost;
    readonly #dependencies: JobMenuDependencies;
    readonly #menu: PageActionsMenuManager;
    readonly #detailsSequence = new SequenceToken();
    #trigger: HTMLElement | null = null;
    #jobs: readonly StudioJob[] = [];
    #index: number | null = null;

    constructor(host: StudioPageHost, dependencies: JobMenuDependencies) {
        this.#host = host;
        this.#dependencies = dependencies;
        this.#menu = new PageActionsMenuManager({ host: { on: host.listen }, alwaysDropdown: true, selectors: { trigger: '.studio-job-more, .studio-output-more' }, onBeforeShow: () => this.#renderCommands() });
        host.signal().addEventListener('abort', this.close, { once: true });
    }

    open(jobs: readonly StudioJob[], trigger: HTMLElement, outputIndex: number | null = null): void {
        const stack = trigger.closest('.studio-job-row-buttons, .studio-output-actions');
        if (!(stack instanceof HTMLElement) || !jobs.some((job) => job.task !== null)) return;
        if (this.#trigger !== trigger) this.close();
        const host = this.#host.ui.jobMenu;
        if (!this.#menu.initialize(stack, host)) return;
        this.#jobs = jobs;
        this.#index = outputIndex;
        this.#trigger = trigger;
        this.#menu.show();
    }

    #representative(): StudioJob | null {
        return [...this.#jobs].reverse().find((job) => job.task !== null) ?? null;
    }

    #visibleImages(): StudioBatchSlot[] {
        return batchSlots(this.#host.state, this.#jobs).filter(({ job, index }) => isVisibleResultImage(this.#host.state, job, index));
    }

    #conversationId(): string | null {
        const ids = new Set(this.#jobs.flatMap((job) => (job.task?.origin.type === 'chat' && job.task.origin.conversationId !== null ? [job.task.origin.conversationId] : [])));
        const [id] = ids;
        return ids.size === 1 && id !== undefined ? id : null;
    }

    #renderCommands(): void {
        const job = this.#representative();
        if (job === null || job.task === null) return;
        const menu = requireStudioChild(this.#host.ui.jobMenu, '.page-actions__menu', HTMLElement);
        const buttons: TrustedHtml[] = [];
        const task = job.task;
        const group = this.#index === null && isGroupedResult(this.#host.state, this.#jobs);
        if (this.#index !== null) {
            const index = this.#index;
            if (canResolveStudioOutputForHandoff(job, index)) buttons.push(renderJobMenuCommand('edit', i18n.t('studio.tile.edit'), 'edit'), renderJobMenuCommand('upscale', i18n.t('studio.tile.upscale'), 'fullscreen'));
            if (canCompareStudioOutput(job, index)) buttons.push(renderJobMenuCommand('compare', i18n.t('contentPreview.comparison.open'), 'image-compare'));
            if (areFilesAccessible(job)) buttons.push(renderJobMenuCommand('copy', i18n.t('studio.jobMenu.copyImage'), 'copy'), renderJobMenuCommand('download', i18n.t('studio.tile.download'), 'download'), renderJobMenuCommand('files', i18n.t('studio.jobMenu.showInFiles'), 'folder'));
            if (this.#trigger?.matches('.studio-output-more')) buttons.push(renderJobMenuCommand('detach', i18n.t('studio.tile.detachFromGroup'), 'file-image'));
            this.#setCommands(menu, buttons);
            return;
        }
        const { access } = this.#host.state;
        const visible = access.readFiles ? this.#visibleImages() : [];
        const images = visible.filter((slot) => areFilesAccessible(slot.job));
        const produced = images.length;
        if (this.#jobs.some(isCancellable)) {
            const { disabled, 'aria-description': description } = cancellationControlState(access.rename, true);
            buttons.push(renderJobMenuCommand('cancel', this.#jobs.length === 1 ? i18n.t('studio.job.cancel') : i18n.t('studio.job.cancelBatch'), 'stop', disabled, description));
        }
        if (!task.imageUnavailable) buttons.push(renderJobMenuCommand('settings', i18n.t('studio.recipe.useSettings'), 'parameters'));
        if (!task.imageUnavailable && isTaskTerminal(task) && jobOperation(job) !== 'image_upscale' && visible.some((slot) => slot.job === job)) buttons.push(renderJobMenuCommand('variations', i18n.t('studio.recipe.variations'), 'replace'));
        const singleImage = !group ? images[0] : undefined;
        if (singleImage !== undefined && canResolveStudioOutputForHandoff(singleImage.job, singleImage.index)) buttons.push(renderJobMenuCommand('edit', i18n.t('studio.tile.edit'), 'edit'), renderJobMenuCommand('upscale', i18n.t('studio.tile.upscale'), 'fullscreen'));
        if (singleImage !== undefined && canCompareStudioOutput(singleImage.job, singleImage.index)) buttons.push(renderJobMenuCommand('compare', i18n.t('contentPreview.comparison.open'), 'image-compare'));
        if (!group && produced > 0) buttons.push(renderJobMenuCommand('copy', i18n.t('studio.jobMenu.copyImage'), 'copy'));
        if (produced > 0) {
            const downloadLabel = produced === 1 ? i18n.t('studio.tile.download') : this.#jobs.some((member) => images.filter((slot) => slot.job === member).length < historyImageCount(member)) ? i18n.t('studio.jobMenu.downloadPage') : i18n.t('studio.jobMenu.downloadAll');
            buttons.push(renderJobMenuCommand('download', downloadLabel, 'download'));
        }
        if (!group && produced > 0) buttons.push(renderJobMenuCommand('files', i18n.t('studio.jobMenu.showInFiles'), 'folder'));
        if (access.rename && this.#jobs.length <= STUDIO_BATCH_LIMIT && this.#jobs.every(isRenamable)) buttons.push(renderJobMenuCommand('rename', i18n.t('studio.job.rename'), 'rename'));
        buttons.push(renderJobMenuCommand('details', i18n.t('studio.jobMenu.details'), 'info'));
        if (this.#conversationId() !== null) buttons.push(renderJobMenuCommand('conversation', i18n.t('studio.jobMenu.openConversation'), 'chat'));
        const deletion = renderJobDeletionCommand(this.#jobs, access.submit);
        if (deletion) buttons.push(deletion);

        this.#setCommands(menu, buttons);
    }

    #setCommands(menu: HTMLElement, buttons: readonly TrustedHtml[]): void {
        replaceChildrenFromTrustedHtml({ element: menu, html: joinUiHtml(buttons) });
        refreshHeaderActionsLayout(() => menu);
    }

    readonly syncCancellationAccess = (): void => {
        const trigger = this.#trigger;
        if (trigger === null) return;
        const button = optionalStudioChild(this.#host.ui.jobMenu, '[data-menu-command="cancel"]', HTMLButtonElement);
        if (button === null) return;
        const { disabled, 'aria-description': description } = cancellationControlState(this.#host.state.access.rename, this.#jobs.some(isCancellable));
        const restoreFocus = disabled && this.#host.documentRef.activeElement === button;
        button.disabled = disabled;
        syncAttributeValue(button, 'aria-description', description);
        if (restoreFocus && (button.parentElement === null || !focusFirstPageActionsControl(button.parentElement))) trigger.focus({ preventScroll: true });
    };

    forget(job: StudioJob): void {
        if (this.#jobs.includes(job)) this.close();
    }

    readonly close = (): void => {
        this.#menu.dispose();
        this.#trigger = null;
        this.#jobs = [];
        this.#index = null;
    };

    activateOutput(command: string, job: StudioJob, index: number, trigger?: HTMLElement): void {
        if (!this.#host.state.access.readFiles || !areFilesAccessible(job) || isDeletionActive(job)) return;
        const output = outputAt(job, index);
        if (output?.type !== 'produced' || output.availability === 'missing' || output.availability === 'replaced') return;
        switch (command) {
            case 'download':
                this.#dependencies.actions.download(job, index);
                return;
            case 'compare':
                if (canCompareStudioOutput(job, index)) this.#dependencies.compare(job, index, trigger);
                return;
            case 'edit':
            case 'upscale':
                if (canResolveStudioOutputForHandoff(job, index)) this.#dependencies.handoff(job, index, command);
                return;
            case 'copy':
                this.#copy(job, index);
                return;
            case 'files':
                this.#openFiles(job, index);
                return;
        }
    }

    activateHistory(command: string, job: StudioJob, trigger: HTMLElement): void {
        if (command === 'details') this.#showDetails([job], trigger);
        else if (command === 'conversation' && job.task?.origin.type === 'chat') this.#openConversation(job.task.origin.conversationId);
        else {
            const index = singleProducedIndex(job);
            if (index !== null) this.activateOutput(command, job, index, trigger);
        }
    }

    activate(command: string): void {
        const { recipe, actions } = this.#dependencies;
        const trigger = this.#trigger;
        const batch = trigger === null ? null : actions.batchOf(trigger);
        if (batch === null || trigger === null || trigger.closest('[inert], [hidden]')) {
            this.close();
            return;
        }
        this.#jobs = stageBatchJobs(this.#host.state, batch);
        const job = this.#index === null ? this.#representative() : (actions.jobOf(trigger) ?? this.#jobs[0]);
        if (job == null) return;
        if (this.#index !== null) {
            if (!isVisibleResultImage(this.#host.state, job, this.#index)) return;
            if (command === 'detach') actions.placeImage(trigger, job, batch, true);
            else this.activateOutput(command, job, this.#index, trigger);
            return;
        }
        switch (command) {
            case 'delete':
                if (this.#trigger !== null) this.#dependencies.delete(this.#trigger);
                return;
            case 'cancel':
                for (const member of this.#jobs) actions.cancel(member);
                return;
            case 'settings':
            case 'variations':
                recipe.use(job, command === 'variations');
                return;
            case 'edit':
            case 'upscale':
            case 'compare':
            case 'copy':
            case 'files': {
                const [visibleImage] = this.#visibleImages();
                if (visibleImage !== undefined && !isGroupedResult(this.#host.state, this.#jobs)) this.activateOutput(command, visibleImage.job, visibleImage.index, trigger);
                return;
            }
            case 'download':
                actions.downloadAll(this.#jobs, this.#visibleImages());
                return;
            case 'rename':
                if (this.#trigger !== null) this.#dependencies.rename(this.#jobs, this.#trigger);
                return;
            case 'details':
                this.#showDetails(this.#jobs, trigger);
                return;
            case 'conversation':
                this.#openConversation(this.#conversationId());
                return;
        }
    }

    #showDetails(jobs: readonly StudioJob[], trigger: HTMLElement): void {
        const request = this.#detailsSequence.next();
        showStudioJobDetails(this.#host, this.#dependencies.jobs, jobs, trigger, () => this.#detailsSequence.isActive(request));
    }

    #openConversation(conversationId: string | null): void {
        const id = conversationId === null ? null : parseConversationId(conversationId);
        if (id !== null) this.#host.navigate('chat/conversation/:conversationId', { conversationId: id });
    }

    #copy(job: StudioJob, index: number): void {
        const taskId = job.taskId;
        const clipboard = this.#host.documentRef.defaultView?.navigator.clipboard;
        if (taskId === null) return;
        if (clipboard === undefined || typeof clipboard.write !== 'function' || typeof ClipboardItem !== 'function') {
            this.#host.feedback.warning(i18n.t('common.clipboard.copyUnavailable'));
            return;
        }
        this.#host.run('StudioCopyImage', async () => {
            const png = this.#dependencies.media.load(this.#host, taskId, index).then(async (media) => {
                if (media.type === 'superseded' || (media.type === 'ready' && !this.#dependencies.media.owns(taskId, index, media.response))) throw new DOMException('Studio output request was superseded.', 'AbortError');
                if (media.type === 'failed') throw media.error;
                if (media.type !== 'ready') throw new Error('Studio output is unavailable');
                if (media.response.body.type === 'image/png') return media.response.body;
                const bitmap = await createImageBitmap(media.response.body);
                try {
                    const canvas = this.#host.documentRef.createElement('canvas');
                    canvas.width = bitmap.width;
                    canvas.height = bitmap.height;
                    const context = canvas.getContext('2d');
                    if (context === null) throw new Error('Studio output cannot be encoded for the clipboard');
                    context.drawImage(bitmap, 0, 0);
                    return await encodeCanvasImage(canvas, 'image/png');
                } finally {
                    bitmap.close();
                }
            });
            try {
                await Promise.all([clipboard.write([new ClipboardItem({ 'image/png': png })]), png]);
                if (this.#host.isCurrent()) this.#host.feedback.success(i18n.t('common.clipboard.copied'));
            } catch (error) {
                if (isAbortError(error)) return;
                this.#host.feedback.handle(ensureError(error), 'StudioCopyImage', { severity: 'warn' });
                if (this.#host.isCurrent()) this.#host.feedback.warning(i18n.t('common.clipboard.copyFailed'));
            }
        });
    }

    #openFiles(job: StudioJob, index: number): void {
        this.#host.run('StudioOpenOutputFile', async () => {
            await this.#dependencies.jobs.load(job);
            if (!this.#host.isCurrent()) return;
            const output = outputAt(job, index);
            if (output?.type !== 'produced' || output.workspacePath === null) {
                this.#host.feedback.warning(i18n.t('studio.tile.missing'));
                return;
            }
            this.#host.navigate('fileExplorer', buildFileExplorerDeepLinkQuery(fileExplorerRevealTarget(output.workspacePath)));
        });
    }
}

export { JobMenuController };
