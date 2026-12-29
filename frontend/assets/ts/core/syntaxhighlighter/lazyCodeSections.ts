/* SoAI - Viewport-driven syntax token rendering [frontend/assets/ts/core/syntaxhighlighter/lazyCodeSections.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { resolveAll } from '@core/dom/dom.ts';
import { visitTokenSegments } from '@core/syntaxhighlighter/tokenization.ts';
import type { Token } from '@core/syntaxhighlighter/types.ts';

const SECTION_LENGTH = 4096;
const disposers = new WeakMap<Element, () => void>();

const renderTokens = (documentRef: Document, text: string, tokens: Token[], from = 0, to = text.length): DocumentFragment => {
    const fragment = documentRef.createDocumentFragment();
    visitTokenSegments(
        text,
        tokens,
        (segment, className) => {
            if (className === null) {
                fragment.appendChild(documentRef.createTextNode(segment));
                return;
            }
            const span = documentRef.createElement('span');
            span.className = className;
            span.textContent = segment;
            fragment.appendChild(span);
        },
        from,
        to
    );
    return fragment;
};

const sectionEnd = (text: string, from: number): number => {
    const limit = from + SECTION_LENGTH;
    if (limit >= text.length) return text.length;
    const newline = text.slice(from, limit).lastIndexOf('\n');
    if (newline >= 0) return from + newline + 1;
    return (text.codePointAt(limit - 1) ?? 0) > 0xffff ? limit - 1 : limit;
};

const disposeLazyCodeSections = (container: Element): void => {
    disposers.get(container)?.();
    for (const pre of resolveAll('pre.code-block', container)) disposers.get(pre)?.();
};

const mountLazyCodeSections = (pre: HTMLPreElement, code: HTMLElement, text: string, tokens: Token[]): void => {
    const documentRef = code.ownerDocument;
    const ranges = new Map<Element, { from: number; to: number }>();
    const pending = new Set<Element>();
    const selected = new Set<Element>();
    let disposed = false;

    const retrySelection = (): void => {
        documentRef.removeEventListener('selectionchange', retrySelection);
        for (const section of selected) pending.add(section);
        selected.clear();
        queue.schedule(true);
    };

    const dispose = (): void => {
        disposed = true;
        observer.disconnect();
        queue.dispose();
        documentRef.removeEventListener('selectionchange', retrySelection);
        disposers.delete(pre);
    };

    const isMounted = (): boolean => pre.isConnected && code.parentElement === pre;

    const render = (): void => {
        if (!isMounted()) {
            dispose();
            return;
        }
        const selection = documentRef.getSelection();
        const selectionRanges = selection && !selection.isCollapsed ? Array.from({ length: selection.rangeCount }, (_unused, index) => selection.getRangeAt(index)) : [];
        for (const section of pending) {
            pending.delete(section);
            const range = ranges.get(section);
            if (!range) continue;
            if (selectionRanges.some((selectionRange) => selectionRange.intersectsNode(section))) {
                selected.add(section);
                documentRef.addEventListener('selectionchange', retrySelection);
                continue;
            }
            section.replaceChildren(renderTokens(documentRef, text, tokens, range.from, range.to));
            observer.unobserve(section);
            ranges.delete(section);
            break;
        }
        if (!ranges.size) dispose();
        else if (pending.size) queue.schedule(true);
    };

    const queue = new AnimationFrameRenderQueue<boolean>({ label: 'Syntax highlighting', merge: () => true, render });
    const observer = new IntersectionObserver(
        (entries) => {
            if (disposed) return;
            if (!isMounted()) {
                dispose();
                return;
            }
            for (const entry of entries) {
                if (entry.isIntersecting && ranges.has(entry.target)) pending.add(entry.target);
                else {
                    pending.delete(entry.target);
                    selected.delete(entry.target);
                }
            }
            if (!selected.size) documentRef.removeEventListener('selectionchange', retrySelection);
            if (pending.size) queue.schedule(true);
        },
        { rootMargin: '100% 100%' }
    );

    disposers.set(pre, dispose);
    for (let from = 0; from < text.length;) {
        const to = sectionEnd(text, from);
        const section = documentRef.createElement('span');
        section.className = 'code-block-section';
        if ((from === 0 || text[from - 1] === '\n') && text[to - 1] === '\n') section.classList.add('code-block-section--lines');
        section.textContent = text.slice(from, to);
        code.appendChild(section);
        ranges.set(section, { from, to });
        observer.observe(section);
        from = to;
    }
};

export { disposeLazyCodeSections, mountLazyCodeSections, renderTokens };
