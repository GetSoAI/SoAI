/* SoAI - Studio output tile states, media loading and settle motion [frontend/assets/ts/pages/studio/controllers/OutputTilesController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { insertWithPresence, isPresenceExiting, removeWithPresence } from '@core/animations/presence/public.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';
import { EMPTY_UI_HTML, uiHtml } from '@core/security/uiHtml.ts';
import { dom } from '@core/dom/dom.ts';
import { reconcileElementChildrenFromTrustedHtml } from '@core/dom/childNodeReconciliation.ts';
import { runWithAbortSignalScope } from '@core/errors/abort.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { revealMedia } from '@core/ui/media/mediaReveal.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { tileState } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { morphStudioElements } from '@pages/studio/rendering/composerElementsWidget.ts';
import { measureViewportBox } from '@core/layout/elementGeometry.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { renderTile, renderTileBadges, renderTileOverlays, renderUnavailableMedia, syncPendingTile, TILE_ASPECT_PROPERTY, type StudioTileContext } from '@pages/studio/rendering/jobCardWidget.ts';
import type { StudioOutputMedia } from '@pages/studio/services/outputMediaManager.ts';

const DECODE_BUDGET = 36;
const CONCURRENT_TILE_READS = 4;
const MEDIA_LOADING_CLASS = 'is-media-loading';
const PENDING_CLASS = 'is-pending';
const OUTPUT_IMAGE_SELECTOR = 'img.studio-output-image';

interface OutputTilesHooks {
    readonly media: StudioOutputMedia;
    job(key: string): StudioJob | null;
    markMissing(job: StudioJob, index: number): void;
}

const tileSelector = (key: string, index: number): string => `:scope > [data-job="${CSS.escape(key)}"][data-output="${String(index)}"]`;

class OutputTilesController {
    readonly #host: StudioPageHost;
    readonly #hooks: OutputTilesHooks;
    readonly #overlayMarkup = new WeakMap<HTMLElement, string>();
    readonly #badgeMarkup = new WeakMap<HTMLElement, string>();
    readonly #displayed = new Map<HTMLImageElement, () => void>();
    readonly #displayObserver: MutationObserver;
    readonly #queued = new Map<HTMLImageElement, (signal: AbortSignal) => void>();
    readonly #reading = new Map<HTMLImageElement, AbortController>();
    #decodeBudget = DECODE_BUDGET;
    #visibility = new AbortController();

    constructor(host: StudioPageHost, hooks: OutputTilesHooks) {
        this.#host = host;
        this.#hooks = hooks;
        this.#displayObserver = new MutationObserver((records) => {
            if (!records.some((record) => Array.from(record.removedNodes).some((node) => node instanceof HTMLElement && (node.matches(OUTPUT_IMAGE_SELECTOR) || dom.resolve(OUTPUT_IMAGE_SELECTOR, node) !== null)))) return;
            for (const image of this.#displayed.keys()) if (!host.ui.stage.contains(image)) this.#releaseImage(image);
            for (const [image, read] of this.#reading) if (!host.ui.stage.contains(image)) read.abort();
            for (const image of this.#queued.keys()) if (!host.ui.stage.contains(image)) this.#queued.delete(image);
        });
        host.signal().addEventListener(
            'abort',
            () => {
                this.#displayObserver.disconnect();
                for (const image of this.#displayed.keys()) this.#releaseImage(image);
            },
            { once: true }
        );
    }

    setVisible(visible: boolean): void {
        if (!visible) {
            this.#visibility.abort();
            for (const image of this.#queued.keys()) delete image.dataset['requested'];
            this.#queued.clear();
        } else if (this.#visibility.signal.aborted) this.#visibility = new AbortController();
    }

    measureDecodeBudget(): void {
        this.#decodeBudget = Math.max(0, DECODE_BUDGET - this.#displayed.size);
    }

    #context(job: StudioJob, index: number, eager: boolean, grouped: boolean): StudioTileContext {
        const tile = tileState(job, index, this.#host.state);
        const controls = { state: this.#host.state, grouped, canCancel: this.#host.state.access.rename, readFiles: this.#host.state.access.readFiles };
        if (tile.kind !== 'ready' || eager || (job.taskId !== null && this.#hooks.media.cached(job.taskId, index) !== null)) return { deferred: false, ...controls };
        if (this.#decodeBudget === 0) return { deferred: true, ...controls };
        this.#decodeBudget -= 1;
        return { deferred: false, ...controls };
    }

    markup(job: StudioJob, index: number, eager: boolean, grouped: boolean): TrustedHtml {
        return renderTile(job, index, this.#context(job, index, eager, grouped));
    }

    create(job: StudioJob, index: number, grouped: boolean): HTMLElement {
        return requireSingleRootElement({ documentRef: this.#host.documentRef, html: this.markup(job, index, false, grouped) });
    }

    find(outputs: HTMLElement, job: StudioJob, index: number): HTMLElement | null {
        return optionalStudioChild(outputs, tileSelector(job.key, index), HTMLElement);
    }

    patch(row: HTMLElement, slot: HTMLElement, job: StudioJob, index: number, grouped = slot.dataset['grouped'] === 'true'): void {
        const tile = tileState(job, index, this.#host.state);
        const wasPending = slot.dataset['tile']?.startsWith('pending') === true;
        const frame = slot.firstElementChild;
        if (!(frame instanceof HTMLElement)) return;
        slot.dataset['grouped'] = String(grouped);
        if (wasPending && tile.kind === 'pending') {
            syncPendingTile(slot, frame, job, index, tile);
            this.#syncOverlays(slot, job, index, grouped);
            return;
        }
        if (slot.dataset['tile'] === tile.key) {
            this.#syncOverlays(slot, job, index, grouped);
            this.#syncBadges(slot, job, index);
            return;
        }
        slot.dataset['tile'] = tile.key;
        const context = this.#context(job, index, tile.kind === 'ready', grouped);
        const nextFrame = requireSingleRootElement({ documentRef: this.#host.documentRef, html: renderTile(job, index, context) }).firstElementChild;
        if (!(nextFrame instanceof HTMLElement)) return;
        const aspect = nextFrame.style.getPropertyValue(TILE_ASPECT_PROPERTY);
        const pending = studioRef(frame, 'pending');
        if (wasPending && pending !== null && nextFrame.classList.contains(MEDIA_LOADING_CLASS)) {
            frame.classList.add(MEDIA_LOADING_CLASS);
            frame.dataset['settledAspect'] = aspect;
            const overlays = studioRef(frame, 'overlays');
            const focusWithin = overlays?.contains(this.#host.documentRef.activeElement);
            if (overlays !== null) removeWithPresence(overlays);
            pending.before(...Array.from(nextFrame.childNodes));
            if (focusWithin) (optionalStudioChild(frame, '[data-action="studio:remove-output"]', HTMLElement) ?? optionalStudioChild(row, '.studio-job-more', HTMLElement))?.focus({ preventScroll: true });
            return;
        }
        const active = this.#host.documentRef.activeElement;
        const focusAction = active instanceof HTMLElement && slot.contains(active) ? (active.dataset['action'] ?? null) : null;
        const badges = studioRef(frame, 'badges');
        morphStudioElements([
            [
                frame,
                () => {
                    frame.className = nextFrame.className;
                    delete frame.dataset['settledAspect'];
                    frame.style.setProperty(TILE_ASPECT_PROPERTY, aspect);
                    frame.replaceChildren(...Array.from(nextFrame.childNodes), ...(badges === null ? [] : [badges]));
                }
            ]
        ]);
        this.#syncBadges(slot, job, index);
        if (focusAction !== null) ((tile.kind === 'ready' ? optionalStudioChild(slot, `[data-action="${focusAction}"]`, HTMLElement) : null) ?? optionalStudioChild(row, '.studio-job-close, .studio-job-more', HTMLElement))?.focus({ preventScroll: true });
    }

    #syncOverlays(slot: HTMLElement, job: StudioJob, index: number, grouped: boolean): void {
        const overlays = studioRef(slot, 'overlays');
        if (overlays === null) return;
        const markup = renderTileOverlays(job, index, { state: this.#host.state, deferred: dom.resolve('[data-load-only="true"]', slot) !== null, grouped, canCancel: this.#host.state.access.rename, readFiles: this.#host.state.access.readFiles });
        if (this.#overlayMarkup.get(overlays) === markup.html) return;
        this.#overlayMarkup.set(overlays, markup.html);
        reconcileElementChildrenFromTrustedHtml({ target: overlays, html: markup });
    }

    #syncBadges(slot: HTMLElement, job: StudioJob, index: number): void {
        const frame = slot.firstElementChild;
        if (!(frame instanceof HTMLElement)) return;
        const revealed = dom.resolve('img.studio-output-image[data-badges-ready]', frame) !== null;
        const markup = revealed ? renderTileBadges(job, index, this.#host.state) : EMPTY_UI_HTML;
        const badges = studioRef(frame, 'badges');
        if (markup.html === '') {
            if (badges !== null && !isPresenceExiting(badges)) removeWithPresence(badges);
        } else if (badges === null) {
            const group = requireSingleRootElement({ documentRef: this.#host.documentRef, html: uiHtml`<div class="studio-output-badges" data-studio-ref="badges" data-presence-visual-only>${markup}</div>` });
            this.#badgeMarkup.set(group, markup.html);
            insertWithPresence(frame, group, badges);
        } else {
            insertWithPresence(frame, badges);
            const previous = this.#badgeMarkup.get(badges);
            this.#badgeMarkup.set(badges, markup.html);
            replaceContentWithFade(badges, markup.html, () => dom.setHTML(badges, markup), previous);
        }
    }

    loadDeferred(row: HTMLElement, slot: HTMLElement, job: StudioJob, index: number, focus = true): void {
        slot.dataset['tile'] = '';
        this.patch(row, slot, job, index);
        this.load(row);
        if (focus) optionalStudioChild(slot, '.studio-output-open', HTMLElement)?.focus({ preventScroll: true });
    }

    load(row: HTMLElement): void {
        if (this.#host.state.view !== 'results' || !row.isConnected) return;
        for (const image of dom.resolveAll(`.studio-output-frame.${MEDIA_LOADING_CLASS} ${OUTPUT_IMAGE_SELECTOR}`, row)) {
            if (!(image instanceof HTMLImageElement) || image.dataset['requested'] === 'true') continue;
            const slot = image.closest('[data-output]');
            const index = slot instanceof HTMLElement ? Number(slot.dataset['output']) : Number.NaN;
            const job = slot instanceof HTMLElement ? this.#hooks.job(slot.dataset['job'] ?? '') : null;
            const taskId = job?.taskId ?? null;
            if (!(slot instanceof HTMLElement) || job === null || taskId === null || !Number.isInteger(index)) continue;
            image.dataset['requested'] = 'true';
            const cached = this.#hooks.media.cached(taskId, index);
            if (cached !== null) {
                this.#show(row, job, slot, image, index, cached, false);
                continue;
            }
            const viewSignal = this.#visibility.signal;
            this.#queued.set(image, (imageSignal) =>
                this.#host.run('StudioLoadOutput', async (signal) => {
                    try {
                        const result = await runWithAbortSignalScope([signal, viewSignal, imageSignal], (active) => this.#hooks.media.load({ api: this.#host.api, signal: () => active }, taskId, index));
                        if (viewSignal.aborted || result.type === 'superseded' || (result.type === 'ready' && !this.#hooks.media.owns(taskId, index, result.response))) {
                            if (image.isConnected && this.#host.isCurrent()) {
                                delete image.dataset['requested'];
                                this.#host.frame(() => this.load(row));
                            }
                            return;
                        }
                        if (result.type === 'failed') this.#host.feedback.handle(result.error, 'StudioLoadOutput', { severity: 'warn' });
                        this.#show(row, job, slot, image, index, result.type === 'ready' ? result.url : null, result.type === 'missing', result.type === 'failed' ? result.error : null);
                    } finally {
                        this.#reading.delete(image);
                        this.#stopObservingIfIdle();
                        this.#drain();
                    }
                })
            );
        }
        this.#drain();
    }

    #drain(): void {
        if (!this.#host.isCurrent() || this.#visibility.signal.aborted) return;
        while (this.#reading.size < CONCURRENT_TILE_READS && this.#queued.size > 0) {
            const viewportHeight = this.#host.documentRef.documentElement.clientHeight;
            const visible = Array.from(this.#queued.keys()).find((image) => {
                const bounds = measureViewportBox(image);
                return image.isConnected && bounds.bottom > 0 && bounds.top < viewportHeight;
            });
            const image = visible ?? this.#queued.keys().next().value;
            if (image === undefined) return;
            const start = this.#queued.get(image);
            this.#queued.delete(image);
            if (!image.isConnected || start === undefined) continue;
            const read = new AbortController();
            this.#reading.set(image, read);
            this.#observeStage();
            start(read.signal);
        }
    }

    #show(row: HTMLElement, job: StudioJob, slot: HTMLElement, image: HTMLImageElement, index: number, url: string | null, missing: boolean, error: Error | null = null): void {
        const frame = image.closest('.studio-output-frame');
        if (!(frame instanceof HTMLElement) || !image.isConnected || !this.#host.isCurrent()) return;
        if (missing) this.#hooks.markMissing(job, index);
        if (url === null) {
            this.#showUnavailable(frame, image, missing, error);
            return;
        }
        const taskId = job.taskId;
        if (taskId === null) return;
        const release = this.#hooks.media.retain(taskId, index, url);
        if (release === null) {
            delete image.dataset['requested'];
            this.load(row);
            return;
        }
        this.#releaseImage(image);
        this.#displayed.set(image, release);
        this.#observeStage();
        const backdrop = optionalStudioChild(frame, ':scope > .studio-output-backdrop', HTMLImageElement) ?? this.#createBackdrop(frame);
        if (backdrop.getAttribute('src') !== url) backdrop.src = url;
        if (image.getAttribute('src') !== url) image.src = url;
        frame.classList.remove(MEDIA_LOADING_CLASS);
        const viewSignal = this.#visibility.signal;
        this.#host.run('StudioRevealOutput', async (signal) => {
            const decoded = await revealMedia(image);
            if (!image.isConnected || !this.#host.isCurrent()) return;
            if (decoded) {
                this.#settle(frame);
                await runWithAbortSignalScope([signal, viewSignal], (active) => waitForElementAnimations(image, { signal: active }));
                if (!image.isConnected || !this.#host.isCurrent()) return;
                const current = this.#hooks.job(job.key);
                if (current !== null) {
                    image.dataset['badgesReady'] = 'true';
                    this.#syncBadges(slot, current, index);
                }
                return;
            }
            backdrop.remove();
            if (job.taskId !== null) this.#hooks.media.forgetOutput(job.taskId, index, url);
            this.#showUnavailable(frame, image, false);
        });
    }

    #releaseImage(image: HTMLImageElement): void {
        this.#displayed.get(image)?.();
        this.#displayed.delete(image);
        this.#stopObservingIfIdle();
    }

    #observeStage(): void {
        this.#displayObserver.observe(this.#host.ui.stage, { childList: true, subtree: true });
    }

    #stopObservingIfIdle(): void {
        if (this.#displayed.size === 0 && this.#reading.size === 0) this.#displayObserver.disconnect();
    }

    #createBackdrop(frame: HTMLElement): HTMLImageElement {
        const backdrop = this.#host.documentRef.createElement('img');
        backdrop.className = 'studio-output-backdrop';
        backdrop.alt = '';
        backdrop.draggable = false;
        backdrop.setAttribute('aria-hidden', 'true');
        frame.prepend(backdrop);
        return backdrop;
    }

    #settle(frame: HTMLElement): void {
        const pending = studioRef(frame, 'pending');
        if (!frame.classList.contains(PENDING_CLASS) && pending === null) return;
        const aspect = frame.dataset['settledAspect'];
        morphStudioElements([
            [
                frame,
                () => {
                    frame.classList.remove(PENDING_CLASS);
                    if (pending !== null) removeWithPresence(pending);
                    if (aspect === undefined) return;
                    frame.style.setProperty(TILE_ASPECT_PROPERTY, aspect);
                    delete frame.dataset['settledAspect'];
                }
            ]
        ]);
    }

    #showUnavailable(frame: HTMLElement, image: HTMLImageElement, missing: boolean, error: Error | null = null): void {
        const open = image.closest('.studio-output-open');
        if (!(open instanceof HTMLElement) || open.parentElement !== frame) return;
        const unavailable = requireSingleRootElement({ documentRef: this.#host.documentRef, html: renderUnavailableMedia(missing, error) });
        const restoreFocus = open.contains(this.#host.documentRef.activeElement);
        frame.classList.remove(MEDIA_LOADING_CLASS);
        open.replaceWith(unavailable);
        this.#settle(frame);
        if (restoreFocus) optionalStudioChild(unavailable, 'button', HTMLButtonElement)?.focus({ preventScroll: true });
    }
}

export { OutputTilesController };
