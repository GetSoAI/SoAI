/* SoAI - Viewport-scoped Studio history thumbnails [frontend/assets/ts/pages/studio/services/historyThumbnailsDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioOutput } from '@core/api/contracts/studioContracts.ts';
import { dom } from '@core/dom/dom.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isCancelledTaskStatus, normalizeTaskStatusText } from '@core/tasks/operationPayloads.ts';
import { revealMedia } from '@core/ui/media/mediaReveal.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { historyStackIndices } from '@pages/studio/mappers/historyPresentationDomain.ts';
import { firstProducedOutput, jobOutputs } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { isTaskTerminal } from '@pages/studio/mappers/jobStatusDomain.ts';
import { historyThumbPlaceholder } from '@pages/studio/rendering/historyWidget.ts';
import { patchHistoryThumbnail } from '@pages/studio/rendering/historyRowWidget.ts';
import { studioMediaErrorMessage } from '@pages/studio/services/outputMediaManager.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';

const THUMBNAIL_CONCURRENCY = 3;
const RETAINED_THUMBNAILS = 64;
const THUMBNAIL_EDGE = 448;

const resizeThumbnail = async (blob: Blob, width: number, height: number): Promise<Blob> => {
    const scale = Math.min(1, THUMBNAIL_EDGE / Math.max(width, height));
    const bitmap = await createImageBitmap(blob, { resizeWidth: Math.max(1, Math.round(width * scale)), resizeHeight: Math.max(1, Math.round(height * scale)), resizeQuality: 'medium' });
    try {
        const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
        const context = canvas.getContext('2d');
        if (context === null) throw new Error('Thumbnail bitmap renderer is unavailable');
        context.drawImage(bitmap, 0, 0);
        return await canvas.convertToBlob({ type: 'image/webp' });
    } finally {
        bitmap.close();
    }
};

interface ThumbnailRequest {
    readonly taskId: string;
    readonly output: Extract<StudioOutput, { type: 'produced' }>;
    controller: AbortController | null;
    phase: 'queued' | 'loading' | 'resizing' | 'settled';
}

const isFrontCurrent = (job: StudioJob, front: ThumbnailRequest['output']): boolean => {
    const recorded = jobOutputs(job).find((output) => output.index === front.index);
    if (recorded === undefined) return historyStackIndices(job).includes(front.index);
    return recorded.type === 'produced' && recorded.sha256 === front.sha256 && recorded.availability !== 'missing' && recorded.availability !== 'replaced';
};

class HistoryThumbnails {
    readonly #host: StudioPageHost;
    readonly #job: (taskId: string) => StudioJob | null;
    readonly #rows = new Map<HTMLElement, ThumbnailRequest | null>();
    readonly #visible = new Set<HTMLElement>();
    readonly #urls = new Map<HTMLElement, string[]>();
    #observer: IntersectionObserver | null = null;
    #scrollRoot: HTMLElement | null = null;
    #loading = false;
    #active = true;

    constructor(host: StudioPageHost, job: (taskId: string) => StudioJob | null) {
        this.#host = host;
        this.#job = job;
    }

    setScrollRoot(root: HTMLElement | null): void {
        this.#observer?.disconnect();
        this.#observer = null;
        this.#visible.clear();
        for (const row of this.#rows.keys()) this.#sync(row);
        this.#scrollRoot = root;
        for (const row of this.#rows.keys()) this.observe(row);
    }

    setActive(active: boolean): void {
        if (this.#active === active) return;
        this.#active = active;
        this.setScrollRoot(this.#scrollRoot);
    }

    observe(row: HTMLElement): void {
        if (!this.#rows.has(row)) this.#rows.set(row, null);
        if (!this.#active) return;
        this.#observer ??= new IntersectionObserver(
            (entries, observer) => {
                if (observer !== this.#observer) return;
                for (const entry of entries) {
                    const row = entry.target;
                    if (!(row instanceof HTMLElement) || !row.isConnected || !this.#rows.has(row)) continue;
                    if (entry.isIntersecting) this.#visible.add(row);
                    else this.#visible.delete(row);
                    this.#sync(row);
                }
                this.#evict();
                this.#drain();
            },
            { root: this.#scrollRoot, rootMargin: '160px 0px' }
        );
        this.#observer.observe(row);
    }

    unobserve(row: HTMLElement): void {
        this.#observer?.unobserve(row);
        this.#visible.delete(row);
        this.#release(row);
        this.#rows.delete(row);
        studioRef(row, 'thumb')?.removeAttribute('data-thumbnail-shimmer');
    }

    #release(row: HTMLElement): void {
        this.#rows.get(row)?.controller?.abort();
        const thumb = studioRef(row, 'thumb');
        this.#releaseImage(row, thumb);
        if (thumb !== null) {
            thumb.removeAttribute('data-thumbnail-error');
            setTooltipText(thumb, '');
        }
        const open = optionalStudioChild(row, '.studio-history-open', HTMLElement);
        if (open !== null) setTooltipText(open, open.getAttribute('aria-label'));
        this.#rows.set(row, null);
    }

    #releaseImage(row: HTMLElement, thumb: HTMLElement | null): void {
        if (thumb !== null) dom.resolveAll('img', thumb).forEach((image) => image.remove());
        this.#layers(row).forEach((layer) => delete layer.dataset['stackOutput']);
        this.#urls.get(row)?.forEach((url) => URL.revokeObjectURL(url));
        this.#urls.delete(row);
    }

    #layers(row: HTMLElement): HTMLElement[] {
        return dom.resolveAll('[data-stack-layer]', row).filter((layer): layer is HTMLElement => layer instanceof HTMLElement);
    }

    #evict(): void {
        if (this.#urls.size <= RETAINED_THUMBNAILS) return;
        for (const row of this.#urls.keys()) {
            if (this.#visible.has(row)) continue;
            this.#release(row);
            if (this.#urls.size <= RETAINED_THUMBNAILS) break;
        }
    }

    update(row: HTMLElement): void {
        if (!this.#rows.has(row)) return;
        this.#sync(row);
        this.#drain();
    }

    #sync(row: HTMLElement): void {
        const thumb = studioRef(row, 'thumb');
        if (thumb === null) return;
        const visible = this.#visible.has(row);
        if (!visible && this.#rows.get(row)?.phase === 'loading') this.#release(row);
        const taskId = row.dataset['history'] ?? '';
        let request = this.#rows.get(row);
        if (!visible && request == null) {
            thumb.removeAttribute('data-thumbnail-shimmer');
            return;
        }
        const job = this.#job(taskId);
        const output = job === null ? null : firstProducedOutput(job);
        if (request != null && (request.taskId !== taskId || job === null || !isFrontCurrent(job, request.output))) {
            this.#release(row);
            request = null;
        }
        if (visible && output !== null && request == null) {
            request = { taskId, output, controller: null, phase: 'queued' };
            this.#rows.set(row, request);
        }
        const task = job?.task;
        const status = normalizeTaskStatusText(task?.status);
        const eligible = visible && task != null && !task.imageUnavailable && task.cancellationRequestedAtMs === null && !isCancelledTaskStatus(status) && status !== 'failed' && status !== 'error' && task.errorType === null && task.publicError === null;
        const pending = request == null ? !isTaskTerminal(task ?? null) : request.phase !== 'settled';
        thumb.toggleAttribute('data-thumbnail-shimmer', eligible && pending);
    }

    #drain(): void {
        if (this.#loading || !this.#host.isCurrent()) return;
        const batch: Array<() => Promise<void>> = [];
        for (const row of this.#visible) {
            const request = this.#rows.get(row);
            if (request?.phase !== 'queued' || !row.isConnected) continue;
            batch.push(() => this.#load(row, request));
            if (batch.length === THUMBNAIL_CONCURRENCY) break;
        }
        if (batch.length === 0) batch.push(...this.#stackLoads());
        if (batch.length === 0) return;
        this.#loading = true;
        this.#host.run('StudioHistoryThumbnails', async () => {
            try {
                await Promise.all(batch.map((load) => load()));
            } finally {
                this.#loading = false;
                this.#evict();
                this.#drain();
            }
        });
    }

    #stackLoads(): Array<() => Promise<void>> {
        const loads: Array<() => Promise<void>> = [];
        for (const row of this.#visible) {
            const request = this.#rows.get(row);
            const job = request?.phase === 'settled' && this.#urls.has(row) ? this.#job(request.taskId) : null;
            if (request == null || job === null || !row.isConnected) continue;
            const behind = historyStackIndices(job).filter((index) => index !== request.output.index);
            for (const layer of this.#layers(row)) {
                const index = behind[Number(layer.dataset['stackLayer']) - 1];
                if (index === undefined || layer.dataset['stackOutput'] === String(index)) continue;
                layer.dataset['stackOutput'] = String(index);
                loads.push(() => this.#loadLayer(row, layer, request, index));
                if (loads.length === THUMBNAIL_CONCURRENCY) return loads;
            }
        }
        return loads;
    }

    #isCurrent(row: HTMLElement, request: ThumbnailRequest): boolean {
        return this.#host.isCurrent() && row.isConnected && this.#rows.get(row) === request;
    }

    async #loadLayer(row: HTMLElement, layer: HTMLElement, request: ThumbnailRequest, index: number): Promise<void> {
        const current = (): boolean => this.#isCurrent(row, request);
        request.controller ??= new AbortController();
        try {
            const image = await this.#image(row, layer, request, index, request.controller.signal, current);
            if (image !== null) await revealMedia(image);
        } catch (error) {
            if (current()) this.#host.feedback.handle(ensureError(error), 'StudioHistoryStackThumbnail', { severity: 'warn' });
        }
    }

    async #image(row: HTMLElement, parent: HTMLElement, request: ThumbnailRequest, index: number, signal: AbortSignal, current: () => boolean, received?: () => void): Promise<HTMLImageElement | null> {
        const response = await this.#host.api.studio.output(request.taskId, index, { signal });
        if (!current()) return null;
        const blob = await response.blob();
        if (!current()) return null;
        received?.();
        const resized = await resizeThumbnail(blob, request.output.width, request.output.height);
        if (!current()) return null;
        const url = URL.createObjectURL(resized);
        this.#urls.set(row, [...(this.#urls.get(row) ?? []), url]);
        const image = this.#host.documentRef.createElement('img');
        image.alt = '';
        image.draggable = false;
        image.src = url;
        parent.append(image);
        return image;
    }

    async #load(row: HTMLElement, request: ThumbnailRequest): Promise<void> {
        const thumb = studioRef(row, 'thumb');
        const current = (): boolean => this.#isCurrent(row, request);
        const front = studioRef(row, 'thumb-front');
        if (thumb === null || front === null || !current() || !this.#visible.has(row)) return;
        const controller = new AbortController();
        thumb.removeAttribute('data-thumbnail-error');
        const job = this.#job(request.taskId);
        if (job !== null) patchHistoryThumbnail(row, historyThumbPlaceholder(job));
        request.phase = 'loading';
        request.controller = controller;
        try {
            const image = await this.#image(row, front, request, request.output.index, controller.signal, current, () => (request.phase = 'resizing'));
            if (image !== null && !(await revealMedia(image)) && current()) throw new Error('Thumbnail image could not be decoded');
        } catch (error) {
            if (!current()) return;
            this.#releaseImage(row, thumb);
            thumb.setAttribute('data-thumbnail-error', '');
            patchHistoryThumbnail(row, 'warning');
            const failure = ensureError(error);
            setTooltipText(thumb, studioMediaErrorMessage(failure));
            const open = optionalStudioChild(row, '.studio-history-open', HTMLElement);
            if (open !== null) setTooltipText(open, studioMediaErrorMessage(failure));
            this.#host.feedback.handle(failure, 'StudioHistoryThumbnail', { severity: 'warn' });
        } finally {
            request.controller = null;
            request.phase = 'settled';
            if (current()) thumb.removeAttribute('data-thumbnail-shimmer');
        }
    }

    reset(): void {
        this.#observer?.disconnect();
        this.#observer = null;
        for (const row of this.#rows.keys()) this.unobserve(row);
        this.#visible.clear();
    }
}

export { HistoryThumbnails };
