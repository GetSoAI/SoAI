/* SoAI - Studio output viewer over the shared content preview [frontend/assets/ts/pages/studio/controllers/ViewerController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence } from '@core/animations/presence/public.ts';
import { buildFileExplorerPreviewUrl } from '@core/api/endpoints/fileExplorerPaths.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { isAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { requireContentPreviewModalService } from '@core/ui/modals/contentpreview/service.ts';
import type { ContentPreviewImageComparison, ContentPreviewImageComparisonTarget, ContentPreviewImageMetadata, ContentPreviewImageNavigation, ContentPreviewImageNavigationDirection, ContentPreviewMediaRequest } from '@core/ui/modals/contentpreview/types.ts';
import type { StudioOutput } from '@core/api/contracts/studioContracts.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { formatDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { batchSlots, type StudioBatchSlot } from '@pages/studio/mappers/batchDomain.ts';
import { isStudioOutputAvailableForHandoff, isVisibleResultImage, jobCount, jobOperation, jobOutputs, jobTitle, modelName, outputAt } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { studioDraftSource } from '@pages/studio/services/draftMediaDomain.ts';
import { studioMediaErrorMessage, type StudioOutputMedia } from '@pages/studio/services/outputMediaManager.ts';
import { createStudioImagePreview, NO_STUDIO_IMAGE_EDITING, studioArtifactShareSource, studioWorkspaceShareSource } from '@pages/studio/modals/imagePreviewDomain.ts';
import { loadingRow } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { seedReusable } from '@pages/studio/state/selectorsDomain.ts';
import { removedResultImages } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { stageBatchJobs, stageBatchOf } from '@pages/studio/state/stageBatchState.ts';

type StudioProducedOutput = Extract<StudioOutput, { type: 'produced' }>;

interface ViewerHooks {
    readonly jobs: JobsController;
    readonly media: StudioOutputMedia;
    missing(job: StudioJob, index: number): void;
    missingSource(taskId: string, index: number): void;
    edit(job: StudioJob, index: number): void;
    upscale(job: StudioJob, index: number): void;
    useSeed(job: StudioJob, seed: string): void;
}

interface OutputOpening {
    readonly taskId: string | null;
    readonly trigger: HTMLElement;
    indicator: HTMLElement | null;
}

const isViewable = (output: StudioOutput): output is StudioProducedOutput => output.type === 'produced' && output.availability !== 'missing';

class ViewerController {
    readonly #host: StudioPageHost;
    readonly #hooks: ViewerHooks;
    readonly #sequence = new SequenceToken();
    #shownTaskId: string | null = null;
    #opening: OutputOpening | null = null;

    constructor(host: StudioPageHost, hooks: ViewerHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    open(job: StudioJob, index: number, trigger?: HTMLElement, compareOriginal = false): void {
        if (trigger !== undefined && this.#opening?.trigger === trigger) return;
        this.cancelTileOpen();
        const sequence = this.#sequence.next();
        this.#host.run('StudioViewerOpen', async (signal) => {
            const isCurrent = (): boolean => this.#isCurrent(sequence);
            if (!isCurrent()) return;
            const opening = trigger === undefined ? null : this.#showLoading(job.taskId, trigger);
            try {
                const request = await this.#request(job, index, isCurrent, signal, compareOriginal);
                if (request !== null) this.#present({ ...request, startFullscreen: true }, isCurrent);
            } finally {
                if (opening !== null && this.#opening === opening) this.#clearLoading(opening);
            }
        });
    }

    #showLoading(taskId: string | null, trigger: HTMLElement): OutputOpening {
        const opening: OutputOpening = { taskId, trigger, indicator: null };
        this.#opening = opening;
        setAriaBusy(trigger, true);
        this.#host.frame(() => {
            const tile = trigger.closest('.studio-output');
            if (this.#opening !== opening || tile === null || !tile.isConnected) return;
            const markup = uiHtml`<div class="studio-output-viewer-loading" data-presence data-presence-visual-only>${loadingRow(i18n.t('common.loading'), 'studio-loading studio-loading-chip')}</div>`;
            opening.indicator = requireSingleRootElement({ documentRef: this.#host.documentRef, html: markup });
            insertWithPresence(tile, opening.indicator);
        });
        return opening;
    }

    #clearLoading(opening: OutputOpening): void {
        this.#opening = null;
        setAriaBusy(opening.trigger, false);
        if (opening.indicator !== null) removeWithPresence(opening.indicator);
    }

    cancelTileOpen(): void {
        if (this.#opening === null) return;
        this.#sequence.next();
        this.#clearLoading(this.#opening);
    }

    forget(taskId: string): void {
        if (this.#opening?.taskId === taskId) this.cancelTileOpen();
        if (this.#shownTaskId !== taskId) return;
        this.#sequence.next();
        this.#shownTaskId = null;
        const preview = requireContentPreviewModalService();
        if (preview.isOpen()) preview.close();
    }

    openReference(sourceId: string): void {
        const source = studioDraftSource(this.#host.state.draft, sourceId);
        if (source === null) return;
        this.cancelTileOpen();
        this.#shownTaskId = null;
        const sequence = this.#sequence.next();
        const isCurrent = (): boolean => this.#isCurrent(sequence) && studioDraftSource(this.#host.state.draft, sourceId) === source;
        this.#host.run('StudioReferenceViewerOpen', async () => {
            if (!isCurrent()) return;
            const path = source.upload === 'ready' ? source.path : null;
            const options = {
                headerDescription: formatDimensions(source.width, source.height),
                title: source.name,
                imageMetadata: { contentType: source.file?.type ?? null, contentLength: source.file?.size ?? null },
                ...NO_STUDIO_IMAGE_EDITING
            };
            const identity = source.sourceOutput;
            const shareSource = studioWorkspaceShareSource(path);
            if (identity !== null) {
                const media = await this.#hooks.media.load(this.#host, identity.taskId, identity.index);
                if (!isCurrent()) return;
                if (media.type === 'ready' && this.#hooks.media.owns(identity.taskId, identity.index, media.response)) {
                    this.#present(createStudioImagePreview(this.#host, { type: 'artifact', identity, bytes: media.response.body, path, shareSource: studioArtifactShareSource(identity) }, options), isCurrent);
                } else if (media.type === 'failed') throw media.error;
                else if (media.type === 'missing') {
                    this.#host.feedback.warning(i18n.t('studio.tile.missing'));
                    this.#hooks.missingSource(identity.taskId, identity.index);
                }
                return;
            }
            if (source.file !== null) this.#present(createStudioImagePreview(this.#host, { type: 'local', file: source.file, path, shareSource }, options), isCurrent);
            else if (path !== null) this.#present(createStudioImagePreview(this.#host, { type: 'workspace', path, shareSource, url: buildFileExplorerPreviewUrl(path, false) }, options), isCurrent);
        });
    }

    #isCurrent(sequence: number): boolean {
        return this.#sequence.isActive(sequence) && this.#host.isCurrent();
    }

    #present(request: ContentPreviewMediaRequest, isCurrent: () => boolean): void {
        let installed = false;
        try {
            if (!isCurrent()) return;
            requireContentPreviewModalService().open(request);
            installed = true;
        } finally {
            if (!installed) request.onSourceUrlRelease?.();
        }
    }

    #group(job: StudioJob): readonly StudioBatchSlot[] {
        const batch = stageBatchOf(this.#host.state.stage, job.key);
        const members = batch === null ? [job] : stageBatchJobs(this.#host.state, batch);
        return batchSlots(this.#host.state, members).filter((slot) => isVisibleResultImage(this.#host.state, slot.job, slot.index));
    }

    async #request(job: StudioJob, index: number, isCurrent: () => boolean, signal?: AbortSignal, compareOriginal = false): Promise<ContentPreviewMediaRequest | null> {
        const taskId = job.taskId;
        if (taskId === null) return null;
        const listed = outputAt(job, index);
        if (listed !== null && isViewable(listed) && listed.workspacePath === null && job.detail === null) await this.#hooks.jobs.load(job);
        if (!isCurrent()) return null;
        const output = outputAt(job, index);
        if (output === null || !isViewable(output)) return null;
        const operation = jobOperation(job);
        let comparisonAvailable = job.detail?.comparisonSourceAvailable === true;
        if (!comparisonAvailable && output.publication === 'saved' && (operation === 'image_edit' || (operation === 'image_upscale' && job.detail?.comparisonSourceAvailable === undefined))) {
            try {
                const detail = await runWithAbortSignalScope([this.#host.signal(), signal], (activeSignal) => this.#host.api.studio.get(taskId, { signal: activeSignal }));
                comparisonAvailable = detail.taskId === taskId && detail.comparisonSourceAvailable === true;
            } catch (error) {
                if (!isAbortError(error) && isCurrent()) errorHandler.warn('StudioViewer', 'Comparison availability could not be checked', ensureError(error));
            }
        }
        if (!isCurrent() || job.taskId !== taskId) return null;
        const media = await this.#hooks.media.load(this.#host, taskId, index);
        if (!isCurrent() || media.type === 'superseded' || (media.type === 'ready' && !this.#hooks.media.owns(taskId, index, media.response))) return null;
        if (media.type === 'missing') {
            this.#hooks.missing(job, index);
            return null;
        }
        if (media.type !== 'ready') {
            if (media.type === 'failed') this.#host.feedback.handle(media.error, 'StudioViewOutput', { severity: 'warn' });
            this.#host.feedback.warning(studioMediaErrorMessage(media.type === 'failed' ? media.error : null));
            return null;
        }
        const current = outputAt(job, index);
        if (job.taskId !== taskId || current === null || !isViewable(current)) return null;
        const path = current.workspacePath;
        const identity = { taskId, index };
        this.#shownTaskId = taskId;
        const available = isStudioOutputAvailableForHandoff(job, index);
        const model = modelName(this.#host.state.catalog, current.executedModel ?? null);
        return createStudioImagePreview(
            this.#host,
            {
                type: 'artifact',
                identity,
                bytes: media.response.body,
                path,
                shareSource: current.publication === 'saved' && current.availability !== 'replaced' ? studioArtifactShareSource(identity) : null
            },
            {
                headerDescription: [formatDimensions(current.width, current.height), model].filter((part) => part !== '').join(' · '),
                title: jobTitle(job),
                imageMetadata: this.#metadata(job, current, operation),
                imageNavigation: this.#navigation(job, index),
                imageComparison: this.#comparison(job, taskId, index, (comparisonAvailable || (compareOriginal && operation === 'image_edit')) && current.publication === 'saved', compareOriginal),
                imageActions: available ? [{ id: 'upscale', label: i18n.t('studio.mode.upscale'), variant: 'neutral', onRequest: () => this.#handoff(() => this.#hooks.upscale(job, index)) }] : null,
                resolveWorkspacePath: available && path !== null ? async () => path : null,
                studioEdit: available ? () => this.#handoff(() => this.#hooks.edit(job, index)) : 'unavailable'
            }
        );
    }

    #metadata(job: StudioJob, output: StudioProducedOutput, operation: string | undefined): ContentPreviewImageMetadata {
        const metadata = { contentType: output.contentType, contentLength: output.sizeBytes };
        const value = output.actualSeed;
        if (value === null) return metadata;
        const use =
            seedReusable(value) && operation !== 'image_upscale'
                ? () => {
                      requireContentPreviewModalService().close();
                      this.#hooks.useSeed(job, value);
                  }
                : undefined;
        return { ...metadata, seed: { value, ...(use === undefined ? {} : { use }) } };
    }

    #comparison(job: StudioJob, taskId: string, index: number, includeSource: boolean, compareOriginal: boolean): ContentPreviewImageComparison | null {
        const targets: ContentPreviewImageComparisonTarget[] = [];
        if (includeSource) targets.push({ label: i18n.t('contentPreview.comparison.original'), load: (signal) => this.#host.api.studio.original(taskId, index, { signal }) });
        const { state } = this.#host;
        const removed = removedResultImages(state, job.key);
        for (const sibling of removed.has(index) ? [] : jobOutputs(job)) {
            const visible = (): boolean => !removedResultImages(state, job.key).has(sibling.index) && isVisibleResultImage(state, job, sibling.index);
            if (sibling.index === index || !visible()) continue;
            targets.push({
                label: i18n.t('studio.viewer.position', { index: i18n.formatNumber(sibling.index + 1), count: i18n.formatNumber(jobCount(job)) }),
                load: async (signal) => {
                    if (!visible()) throw new Error(i18n.t('studio.viewer.loadFailed'));
                    const media = await runWithAbortSignalScope([this.#host.signal(), signal], (active) => this.#hooks.media.load({ api: this.#host.api, signal: () => active }, taskId, sibling.index));
                    if (media.type === 'ready' && visible() && this.#hooks.media.owns(taskId, sibling.index, media.response)) return media.response.body;
                    if (media.type === 'failed') throw media.error;
                    throw new Error(i18n.t('studio.viewer.loadFailed'));
                }
            });
        }
        const [first, ...rest] = targets;
        return first === undefined ? null : { targets: [first, ...rest], signal: this.#host.signal(), startActive: compareOriginal && includeSource };
    }

    #handoff(open: () => void): void {
        requireContentPreviewModalService().close();
        open();
    }

    #navigation(job: StudioJob, index: number): ContentPreviewImageNavigation | null {
        if (removedResultImages(this.#host.state, job.key).has(index)) return null;
        const slots = this.#group(job);
        const position = slots.findIndex((slot) => slot.job === job && slot.index === index);
        const previous = slots[(position - 1 + slots.length) % slots.length];
        const next = slots[(position + 1) % slots.length];
        if (slots.length <= 1 || position < 0 || previous === undefined || next === undefined) return null;
        const label = (target: StudioBatchSlot): string => i18n.t('studio.viewer.position', { index: i18n.formatNumber(slots.indexOf(target) + 1), count: i18n.formatNumber(slots.length) });
        return {
            position: { current: position + 1, total: slots.length },
            previousLabel: i18n.t('contentPreview.actions.previousImage'),
            nextLabel: i18n.t('contentPreview.actions.nextImage'),
            previousLoadingPath: label(previous),
            nextLoadingPath: label(next),
            onRequestPrevious: async (signal) => await this.#page(previous.job, previous.index, 'previous', signal),
            onRequestNext: async (signal) => await this.#page(next.job, next.index, 'next', signal)
        };
    }

    async #page(job: StudioJob, index: number, direction: ContentPreviewImageNavigationDirection, signal?: AbortSignal): Promise<void> {
        const sequence = this.#sequence.next();
        const isCurrent = (): boolean => this.#isCurrent(sequence) && signal?.aborted !== true && !removedResultImages(this.#host.state, job.key).has(index) && isVisibleResultImage(this.#host.state, job, index);
        const request = await this.#request(job, index, isCurrent, signal);
        if (request === null) return;
        let installed = false;
        try {
            const preview = requireContentPreviewModalService();
            if (!isCurrent() || !preview.isOpen()) return;
            installed = await preview.completeImageNavigation(request, direction);
        } finally {
            if (!installed) request.onSourceUrlRelease?.();
        }
    }
}

export { ViewerController };
