/* SoAI - Advanced scroll preview DOM snapshot ownership [frontend/assets/ts/features/chat/chatuimanager/advancedScrollPreviewDomClones.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncStyleProperty } from '@core/dom/patching.ts';
import { dom } from '@core/dom/dom.ts';
import { collectTextNodes } from '@core/dom/textNodes.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureLayoutBox, measureLayoutRectangles } from '@core/layout/elementGeometry.ts';

const BITMAP_WIDTH = 160;
const MAX_BITMAP_HEIGHT = 2048;

type MinimapCloneLayout = {
    topRatio: number;
    heightRatio: number;
};

const collectSourceEntries = (messagesRoot: HTMLElement): HTMLElement[] => {
    return Array.from(messagesRoot.children).filter((child): child is HTMLElement => child instanceof HTMLElement && (child.classList.contains('chat-message') || child.classList.contains('chat-comparison-turn')));
};

const mutationTouchesMessageList = (mutation: MutationRecord, messagesRoot: HTMLElement): boolean => {
    if (mutation.type === 'childList' && mutation.target === messagesRoot) {
        return true;
    }
    if (mutation.type !== 'attributes' || mutation.attributeName !== 'class' || !(mutation.target instanceof HTMLElement) || mutation.target.parentElement !== messagesRoot) {
        return false;
    }
    const previousClasses = new Set((mutation.oldValue ?? '').split(/\s+/).filter(Boolean));
    return mutation.target.classList.contains('chat-message') || mutation.target.classList.contains('chat-comparison-turn') || previousClasses.has('chat-message') || previousClasses.has('chat-comparison-turn');
};

const resolveRoleClass = (source: HTMLElement): 'user' | 'assistant' | 'system' => {
    if (source.classList.contains('user')) {
        return 'user';
    }
    if (source.classList.contains('assistant') || source.classList.contains('chat-comparison-turn')) {
        return 'assistant';
    }
    return 'system';
};

const formatMinimapPercent = (ratio: number): string => `${String(Number((Number.isFinite(ratio) ? Math.max(0, ratio) * 100 : 0).toFixed(4)))}%`;

const resolveMinimapCloneStateSignature = (source: HTMLElement, layout: MinimapCloneLayout): string => {
    return `${resolveRoleClass(source)}|${source.hidden ? '1' : '0'}|${formatMinimapPercent(layout.topRatio)}|${formatMinimapPercent(layout.heightRatio)}`;
};

type TextRun = { text: string; left: number; top: number; width: number; height: number; color: string; font: string; direction: CanvasDirection };
type TextBlock = { left: number; top: number; width: number; height: number; runs: TextRun[] };
type StreamingBlocks = WeakMap<HTMLElement, TextBlock>;

const BLOCK_SELECTOR = 'p, li, pre, h1, h2, h3, h4, h5, h6';

const invalidateMinimapContent = (target: Node, messagesRoot: HTMLElement, streams: WeakMap<HTMLElement, StreamingBlocks>, attributes: boolean): HTMLElement | null => {
    const start = target instanceof HTMLElement ? target : target.parentElement;
    if (!start || start.closest('.message-header, .message-actions')) return null;
    let source: HTMLElement | null = start;
    while (source && source !== messagesRoot && source.parentElement !== messagesRoot) source = source.parentElement;
    if (!source || source === messagesRoot) return null;
    const blocks = streams.get(source);
    if (blocks) {
        if (attributes && !start.closest(BLOCK_SELECTOR)) streams.delete(source);
        else {
            for (let element: HTMLElement | null = start; element && element !== source; element = element.parentElement) blocks.delete(element);
        }
    }
    return source;
};

const measureMinimapContent = (source: HTMLElement, streams: WeakMap<HTMLElement, StreamingBlocks>): ((marker: HTMLElement) => void) => {
    const body = dom.resolveAll('.message-text', source).find((element) => !element.closest('.chat-comparison-turn-slide[inert]'));
    if (!(body instanceof HTMLElement)) return (marker) => marker.replaceChildren();
    const bounds = measureLayoutBox(body);
    if (!bounds.width || !bounds.height) return (marker) => marker.replaceChildren();
    const height = Math.min(MAX_BITMAP_HEIGHT, Math.max(12, Math.ceil((bounds.height * BITMAP_WIDTH) / bounds.width)));
    const range = body.ownerDocument.createRange();
    const streaming = dom.resolve('[data-stream-text-tail="true"]', body) !== null;
    const blocks = streaming ? (streams.get(source) ?? new WeakMap<HTMLElement, TextBlock>()) : null;
    if (blocks) streams.set(source, blocks);
    else streams.delete(source);
    const runs: TextRun[] = [];
    let block: HTMLElement | null = null;
    let measured: TextBlock | null = null;
    let reused = false;
    for (const node of collectTextNodes(body)) {
        const parent = node.parentElement;
        if (!parent || !node.data.trim()) continue;
        if (blocks && !block?.contains(node)) {
            const container = parent.closest(BLOCK_SELECTOR);
            block = container instanceof HTMLElement && body.contains(container) ? container : null;
            measured = null;
            reused = false;
            if (block) {
                const box = measureLayoutBox(block);
                const left = box.left - bounds.left;
                const top = box.top - bounds.top;
                const previous = blocks.get(block);
                if (previous && previous.left === left && previous.top === top && previous.width === box.width && previous.height === box.height) {
                    for (const run of previous.runs) runs.push(run);
                    reused = true;
                } else {
                    measured = { left, top, width: box.width, height: box.height, runs: [] };
                    blocks.set(block, measured);
                }
            }
        }
        if (reused || parent.closest('button, svg, [hidden], [aria-hidden="true"], .inline-activity[data-collapsed="true"] .inline-activity-details')) continue;
        range.selectNodeContents(node);
        const boxes = measureLayoutRectangles(range).filter((box) => box.width > 0 && box.height > 0);
        if (!boxes.length) continue;
        const style = getComputedStyleStrict(parent);
        if (style.visibility !== 'visible') continue;
        const color = style.color;
        const font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
        const direction = style.direction === 'rtl' ? 'rtl' : 'ltr';
        const total = boxes.reduce((sum, box) => sum + box.width, 0);
        let advance = 0;
        let start = 0;
        for (const box of boxes) {
            advance += box.width;
            const end = Math.round((node.length * advance) / total);
            const text = node.data.slice(start, end);
            start = end;
            const run: TextRun = { text, left: box.left - bounds.left, top: box.top - bounds.top, width: box.width, height: box.height, color, font, direction };
            runs.push(run);
            measured?.runs.push(run);
        }
    }
    const images = dom.resolveAll('img', body).flatMap((image) => {
        if (!(image instanceof HTMLImageElement) || !image.complete || !image.naturalWidth || image.closest('[hidden], [aria-hidden="true"], .inline-activity[data-collapsed="true"]')) return [];
        const box = measureLayoutBox(image);
        return box.width && box.height ? [{ image, box }] : [];
    });
    return (marker) => {
        const existing = marker.firstElementChild;
        const canvas = existing instanceof HTMLCanvasElement ? existing : marker.ownerDocument.createElement('canvas');
        if (canvas.width !== BITMAP_WIDTH) canvas.width = BITMAP_WIDTH;
        if (canvas.height !== height) canvas.height = height;
        const context = canvas.getContext('2d');
        if (!context) {
            marker.replaceChildren();
            return;
        }
        context.setTransform(BITMAP_WIDTH / bounds.width, 0, 0, height / bounds.height, 0, 0);
        context.clearRect(0, 0, bounds.width, bounds.height);
        context.textBaseline = 'middle';
        context.textAlign = 'left';
        let last: TextRun | null = null;
        for (const run of runs) {
            if (last?.font !== run.font) context.font = run.font;
            if (last?.color !== run.color) context.fillStyle = run.color;
            if (last?.direction !== run.direction) context.direction = run.direction;
            last = run;
            context.fillText(run.text, run.left, run.top + run.height / 2, run.width);
        }

        for (const { image, box } of images) context.drawImage(image, box.left - bounds.left, box.top - bounds.top, box.width, box.height);
        if (existing !== canvas) marker.replaceChildren(canvas);
    };
};

const syncMinimapCloneState = (target: HTMLElement, source: HTMLElement, layout: MinimapCloneLayout): void => {
    const roleClass = resolveRoleClass(source);
    const className = `chat-advanced-scroll-minimap-message ${roleClass}`;
    if (target.className !== className) {
        target.className = className;
    }
    if (target.hidden !== source.hidden) {
        target.hidden = source.hidden;
    }
    syncStyleProperty(target, 'top', formatMinimapPercent(layout.topRatio));
    syncStyleProperty(target, 'height', formatMinimapPercent(layout.heightRatio));
};

const cloneMinimapMessage = (source: HTMLElement, layout: MinimapCloneLayout): HTMLElement => {
    const marker = source.ownerDocument.createElement('div');
    syncMinimapCloneState(marker, source, layout);
    return marker;
};

const patchMinimapCloneInPlace = (target: HTMLElement, source: HTMLElement, layout: MinimapCloneLayout): void => {
    syncMinimapCloneState(target, source, layout);
};

export { collectSourceEntries, invalidateMinimapContent, measureMinimapContent, cloneMinimapMessage, mutationTouchesMessageList, patchMinimapCloneInPlace, resolveMinimapCloneStateSignature };
export type { StreamingBlocks, MinimapCloneLayout };
