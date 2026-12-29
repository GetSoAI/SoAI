/* SoAI - SVG code preview lifecycle [frontend/assets/ts/core/richtextrenderer/svgCodePreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createDeferred, type Deferred } from '@core/runtime/deferred.ts';
import { dom } from '@core/dom/dom.ts';
import { syncElementShell } from '@core/dom/patching.ts';
import { removeWithPresence, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { renderContentImmediately, transitionContentElements } from '@core/animations/contentFadeTransition.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { createSvgImageSource, MAX_SVG_IMAGE_ELEMENTS } from '@core/security/public.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { createIconSlot } from '@core/ui/icons/view.ts';
import { applyCodePreviewPresentation, collectCodePreviewFadeElements, morphCodePreviewLayout, readCode, readCodePreviewBadge, removeCodePreviewBadge } from '@core/richtextrenderer/codePreviewPresentation.ts';
import { createHtmlCodePreview } from '@core/richtextrenderer/htmlCodePreview.ts';
import { isSvgCodeSource } from '@core/richtextrenderer/svgCodeSource.ts';
import { resolveCodeBlockLanguageLabel } from '@core/syntaxhighlighter/service.ts';

type SvgPreviewState = { loaded?: Deferred<void>; source: string; button: HTMLButtonElement; surface: HTMLImageElement | HTMLIFrameElement | null; dispose?: () => void; captureScroll?: () => void; ready: boolean; failure: string; requestedMode?: SvgPreviewMode };
type SvgPreviewMode = 'preview' | 'code';
type SvgPreviewSnapshot = Readonly<{ pre: HTMLPreElement; source: string; occurrence: number; mode: SvgPreviewMode }>;

const previewStates = new WeakMap<HTMLPreElement, SvgPreviewState>();
const buttonOwners = new WeakMap<HTMLButtonElement, HTMLPreElement>();
const CODE_PREVIEW_SELECTOR = 'pre[data-svg-code="true"], pre[data-html-code="true"]';
const SVG_PREVIEW_ACTION = 'core:toggle-svg-preview';
const CODE_PREVIEW_LOAD_TIMEOUT_MS = 5000;
export const MAX_CODE_PREVIEW_SOURCE_BYTES = 1_048_576;

export const exceedsCodePreviewSourceLimit = (source: string, sourceBytes?: number): boolean => {
    if (sourceBytes !== undefined) return sourceBytes > MAX_CODE_PREVIEW_SOURCE_BYTES;
    return source.length > MAX_CODE_PREVIEW_SOURCE_BYTES || new TextEncoder().encode(source).length > MAX_CODE_PREVIEW_SOURCE_BYTES;
};

const resolveSvgCodeBlocks = (root: Element): HTMLPreElement[] => [...(root instanceof HTMLPreElement && root.matches(CODE_PREVIEW_SELECTOR) ? [root] : []), ...dom.resolveAll(CODE_PREVIEW_SELECTOR, root).filter((element): element is HTMLPreElement => element instanceof HTMLPreElement)];

const disposeSvgCodePreview = (pre: HTMLPreElement): void => {
    stopPresenceAnimation(pre);
    delete pre.dataset['previewLanguageLabel'];
    pre.removeAttribute('data-code-preview-ready');
    const state = previewStates.get(pre);
    if (state) {
        cancelPreviewFade(pre, state);
        removeCodePreviewBadge(pre);
        buttonOwners.delete(state.button);
        state.button.hidden = true;
        removeWithPresence(state.button);
        state.dispose?.();
        state.loaded?.resolve();
        state.surface?.remove();
        previewStates.delete(pre);
    }
    const code = pre.firstElementChild;
    if (code instanceof HTMLElement) code.hidden = false;
};

const cancelPreviewFade = (pre: HTMLPreElement, state: SvgPreviewState): void => {
    if (state.surface !== null) renderContentImmediately({ elements: collectCodePreviewFadeElements(pre, state.surface), subtree: false, render: () => {} });
};

const applyMode = (pre: HTMLPreElement, state: SvgPreviewState): void => {
    applyCodePreviewPresentation(pre, state);
    if (state.ready || state.surface === null) state.loaded?.resolve();
};

const createToggle = (pre: HTMLPreElement, copyButton: HTMLButtonElement | null): HTMLButtonElement => {
    const existing = previewStates.get(pre)?.button ?? dom.resolve('.svg-code-preview-toggle', pre.closest('.message-code-block') ?? pre);
    const button = existing instanceof HTMLButtonElement ? existing : pre.ownerDocument.createElement('button');
    button.type = 'button';
    button.className = 'svg-code-preview-toggle ui-icon-button ui-icon-button-small ui-variant-neutral';
    button.dataset['action'] = SVG_PREVIEW_ACTION;
    if (button.childElementCount === 0) button.appendChild(createIconSlot(pre.ownerDocument, getIconSync('eye-open', { size: 14, strokeWidth: 1.5 })));
    if (copyButton?.parentElement) {
        if (copyButton.previousElementSibling !== button) copyButton.before(button);
    } else if (button.parentElement !== pre) {
        pre.append(button);
    }
    buttonOwners.set(button, pre);
    return button;
};

const prepareSvgCodePreview = (pre: HTMLPreElement, copyButton: HTMLButtonElement | null = null): void => {
    const code = readCode(pre);
    if (code === null) return;
    const source = code.textContent ?? '';
    const sourceIsSvg = isSvgCodeSource(source);
    if (sourceIsSvg || pre.dataset['svgCode'] === 'true') pre.setAttribute('data-language-label', resolveCodeBlockLanguageLabel(source, pre.dataset['language']));
    const sourceIsHtml = !sourceIsSvg && pre.dataset['htmlCode'] === 'true' && Boolean(source.trim());
    if (sourceIsHtml && !pre.isConnected) return;
    if (!sourceIsSvg && !sourceIsHtml) {
        disposeSvgCodePreview(pre);
        delete pre.dataset['svgCode'];
        delete pre.dataset['svgPreviewMode'];
        return;
    }
    if (sourceIsSvg) pre.dataset['svgCode'] = 'true';
    const previous = previewStates.get(pre);
    if (previous?.source === source) {
        if (previous.surface !== null && previous.surface.parentElement !== pre) pre.append(previous.surface);
        createToggle(pre, copyButton);
        applyMode(pre, previous);
        return;
    }
    stopPresenceAnimation(pre);
    if (previous) cancelPreviewFade(pre, previous);
    previous?.dispose?.();
    previous?.loaded?.resolve();
    previous?.surface?.remove();
    for (const image of dom.resolveAll('.svg-code-preview-image, .html-code-preview-frame', pre)) image.remove();
    const state: SvgPreviewState = { source, button: createToggle(pre, copyButton), surface: null, ready: false, failure: '' };
    previewStates.set(pre, state);
    state.button.disabled = true;
    let failure = '';
    if (exceedsCodePreviewSourceLimit(source)) {
        failure = sourceIsHtml ? i18n.t('richText.htmlPreview.tooLarge') : i18n.t('richText.svgPreview.tooLarge');
    } else if (sourceIsHtml) {
        const unavailable = (): void => {
            if (previewStates.get(pre) !== state) return;
            state.dispose?.();
            state.surface?.remove();
            state.surface = null;
            state.failure = i18n.t('richText.htmlPreview.unavailable');
            applyMode(pre, state);
        };
        try {
            const preview = createHtmlCodePreview(
                pre,
                source,
                CODE_PREVIEW_LOAD_TIMEOUT_MS,
                () => {
                    if (previewStates.get(pre) !== state) return;
                    state.ready = true;
                    state.button.disabled = false;
                    applyMode(pre, state);
                },
                unavailable
            );
            state.surface = preview.frame;
            state.dispose = preview.dispose;
            state.captureScroll = preview.captureScroll;
            pre.append(preview.frame);
        } catch (error) {
            errorHandler.debug('RichText', 'HTML preview unavailable', ensureError(error));
            unavailable();
        }
        applyMode(pre, state);
        return;
    } else if (!source.trimEnd().endsWith('>')) {
        applyMode(pre, state);
        return;
    } else {
        try {
            if (/<!DOCTYPE|<!ENTITY/i.test(source)) throw new Error('SVG declarations are unsupported');
            const parsed = new DOMParser().parseFromString(source, 'image/svg+xml');
            const root = parsed.documentElement;
            if (root.localName !== 'svg' || parsed.getElementsByTagName('parsererror').length > 0) throw new Error('Invalid SVG source');
            if (parsed.getElementsByTagName('*').length > MAX_SVG_IMAGE_ELEMENTS) {
                failure = i18n.t('richText.svgPreview.tooLarge');
            } else {
                if (root.namespaceURI === null) {
                    root.removeAttribute('xmlns');
                    root.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
                }
                const imageSource = createSvgImageSource(new XMLSerializer().serializeToString(root));
                const image = pre.ownerDocument.createElement('img');
                image.className = 'svg-code-preview-image';
                image.alt = i18n.t('richText.svgPreview.showPreview');
                image.decoding = 'async';
                image.onload = () => {
                    if (previewStates.get(pre) !== state || image.parentElement !== pre) return;
                    state.dispose?.();
                    state.ready = true;
                    state.button.disabled = false;
                    applyMode(pre, state);
                };
                const unavailable = (): void => {
                    if (previewStates.get(pre) !== state) return;
                    state.dispose?.();
                    state.surface = null;
                    state.ready = false;
                    state.button.disabled = true;
                    state.failure = i18n.t('richText.svgPreview.unavailable');
                    image.remove();
                    applyMode(pre, state);
                };
                const timeout = setTimeout(unavailable, CODE_PREVIEW_LOAD_TIMEOUT_MS);
                image.onerror = unavailable;
                state.dispose = () => {
                    clearTimeout(timeout);
                    image.onload = null;
                    image.onerror = null;
                };
                state.surface = image;
                pre.append(image);
                image.src = imageSource;
            }
        } catch (error) {
            errorHandler.debug('RichText', 'SVG preview unavailable', ensureError(error));
            failure = error instanceof RangeError ? i18n.t('richText.svgPreview.tooLarge') : i18n.t('richText.svgPreview.unavailable');
        }
    }
    state.failure = failure;
    applyMode(pre, state);
};

const prepareSvgCodePreviews = (root: Element, copyButton: HTMLButtonElement | null = null): void => {
    for (const pre of resolveSvgCodeBlocks(root)) prepareSvgCodePreview(pre, copyButton);
};

const waitForPendingCodePreviews = (root: Element): Promise<void[]> | null => {
    const pending = resolveSvgCodeBlocks(root).flatMap((pre) => {
        const state = previewStates.get(pre);
        if (!state || state.surface === null || state.ready || pre.dataset['svgPreviewMode'] === 'code') return [];
        state.loaded ??= createDeferred();
        return [state.loaded.promise];
    });
    return pending.length === 0 ? null : Promise.all(pending);
};

const handleSvgCodePreviewClick = (event: Event): void => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const button = target.closest('[data-action="core:toggle-svg-preview"]');
    if (!(button instanceof HTMLButtonElement)) return;
    event.preventDefault();
    event.stopPropagation();
    if (button.disabled) return;
    const pre = buttonOwners.get(button);
    if (!pre) return;
    const state = previewStates.get(pre);
    const code = readCode(pre);
    if (!state?.ready || state.surface === null || code === null) return;
    const badge = readCodePreviewBadge(pre);
    const mode = (state.requestedMode ?? pre.dataset['svgPreviewMode']) === 'code' ? 'preview' : 'code';
    state.requestedMode = mode;
    const render = (): void => {
        if (previewStates.get(pre) !== state) return;
        delete state.requestedMode;
        state.captureScroll?.();
        morphCodePreviewLayout(pre, badge, () => {
            pre.dataset['svgPreviewMode'] = mode;
            applyMode(pre, state);
        });
    };
    const transition = { elements: collectCodePreviewFadeElements(pre, state.surface), subtree: false, holdEmptyFrame: true, render };
    if (isReducedAnimationScope(pre)) renderContentImmediately(transition);
    else transitionContentElements(transition);
};

const previewSourceKey = (pre: HTMLPreElement, source: string): string => (pre.dataset['htmlCode'] === 'true' ? 'html:' + source : 'svg:' + source.trimEnd());

const collectSvgPreviewModes = (root: Element): SvgPreviewSnapshot[] => {
    const counts = new Map<string, number>();
    return resolveSvgCodeBlocks(root).flatMap((pre) => {
        previewStates.get(pre)?.captureScroll?.();
        const source = previewSourceKey(pre, readCode(pre)?.textContent ?? '');
        const occurrence = counts.get(source) ?? 0;
        counts.set(source, occurrence + 1);
        return [{ pre, source, occurrence, mode: pre.dataset['svgPreviewMode'] === 'code' ? 'code' : 'preview' }];
    });
};

const matchSvgPreviewSnapshots = (root: Element, snapshots: readonly SvgPreviewSnapshot[]): { pre: HTMLPreElement; snapshot: SvgPreviewSnapshot }[] => {
    const bySource = new Map<string, SvgPreviewSnapshot[]>();
    for (const snapshot of snapshots) {
        const occurrences = bySource.get(snapshot.source) ?? [];
        occurrences[snapshot.occurrence] = snapshot;
        bySource.set(snapshot.source, occurrences);
    }
    return collectSvgPreviewModes(root).flatMap((candidate) => {
        const snapshot = bySource.get(candidate.source)?.[candidate.occurrence];
        return snapshot ? [{ pre: candidate.pre, snapshot }] : [];
    });
};

const restoreSvgPreviewModes = (root: Element, snapshots: readonly SvgPreviewSnapshot[]): void => {
    for (const { pre, snapshot } of matchSvgPreviewSnapshots(root, snapshots)) pre.dataset['svgPreviewMode'] = snapshot.mode;
};

const retainSvgCodePreviews = (target: Element, sourceRoot: Element, inPlace = false): Map<Element, Element> => {
    const preservedFrames = new Map<Element, Element>();
    for (const { pre, snapshot } of matchSvgPreviewSnapshots(sourceRoot, collectSvgPreviewModes(target))) {
        const previous = previewStates.get(snapshot.pre);
        const code = readCode(snapshot.pre);
        const nextCode = readCode(pre);
        if (!previous?.surface || !code || !nextCode || pre === snapshot.pre || snapshot.pre.contains(pre) || previewSourceKey(snapshot.pre, previous.source) !== snapshot.source) continue;
        const source = nextCode.textContent ?? '';
        syncElementShell({ target: snapshot.pre, source: pre });
        snapshot.pre.dataset['svgPreviewMode'] = snapshot.mode;
        if (previous.source !== source) {
            code.replaceChildren(...Array.from(nextCode.childNodes));
            previous.source = source;
        }
        if (inPlace && previous.surface instanceof HTMLIFrameElement) {
            preservedFrames.set(snapshot.pre, pre);
        } else {
            disposeSvgCodePreview(pre);
            pre.replaceWith(snapshot.pre);
        }
        applyMode(snapshot.pre, previous);
    }
    return preservedFrames;
};

const disposeSvgCodePreviews = (root: Element): void => {
    for (const pre of resolveSvgCodeBlocks(root)) disposeSvgCodePreview(pre);
};

const stripSvgCodePreviewsForExport = (root: Element, htmlOnly = false): void => {
    const buttonSelector = htmlOnly ? 'pre[data-html-code="true"] .svg-code-preview-toggle' : '.svg-code-preview-toggle';
    for (const button of dom.resolveAll(buttonSelector, root)) {
        if (button instanceof HTMLButtonElement) {
            button.hidden = true;
            removeWithPresence(button);
        }
    }
    for (const surface of dom.resolveAll(htmlOnly ? '.html-code-preview-frame' : '.svg-code-preview-image, .html-code-preview-frame', root)) surface.remove();
    for (const pre of resolveSvgCodeBlocks(root)) {
        if (htmlOnly && pre.dataset['htmlCode'] !== 'true') continue;
        const code = readCode(pre);
        if (code) code.hidden = false;
        removeCodePreviewBadge(pre);
        delete pre.dataset['previewLanguageLabel'];
        pre.removeAttribute('data-code-preview-ready');
    }
};

export { waitForPendingCodePreviews, prepareSvgCodePreview, prepareSvgCodePreviews, handleSvgCodePreviewClick, collectSvgPreviewModes, restoreSvgPreviewModes, retainSvgCodePreviews, disposeSvgCodePreviews, stripSvgCodePreviewsForExport };
export type { SvgPreviewSnapshot };
