/* SoAI - Search landing popup focus and viewport session [frontend/assets/ts/pages/search/controllers/landingSession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { dom } from '@core/dom/dom.ts';
import { measureLayoutBox, measureUiViewportBox, measureVisualViewportBox } from '@core/layout/elementGeometry.ts';
import { observeUiViewport } from '@core/layout/uiViewportObservation.ts';
import { createMicrotaskScheduler } from '@core/primitives/microtaskScheduler.ts';
import type { SearchLandingUiRefs } from '@pages/search/types.ts';

export const bindSearchLandingViewport = (refs: SearchLandingUiRefs, signal: AbortSignal): (() => void) | null => {
    const view = refs.root.ownerDocument.defaultView;
    if (!view) throw new Error('Search landing requires an owning window');
    if (signal.aborted) return null;
    let frame: number | null = null;
    const refresh = (): void => {
        if (signal.aborted || !refs.root.isConnected) return;
        const pane = measureUiViewportBox(refs.root);
        const visual = measureVisualViewportBox(refs.root);
        const content = measureLayoutBox(refs.content);
        const previousInset = parsePositiveCssPixelValue(refs.content.style.getPropertyValue('--search-landing-viewport-inset'), 0);
        const contentTop = content.top - previousInset;
        const visibleTop = Math.max(contentTop, pane.top, visual.top);
        const visibleBottom = Math.min(pane.bottom, visual.bottom);
        dom.setStyle(refs.content, '--search-landing-viewport-inset', `${visibleTop - contentTop}px`);
        dom.setStyle(refs.content, '--search-landing-viewport-height', `${Math.max(0, visibleBottom - visibleTop)}px`);
        const field = measureLayoutBox(refs.combobox);
        const available = Math.max(0, Math.min(pane.bottom, visual.bottom) - field.bottom);
        dom.setStyle(refs.combobox, '--search-landing-panel-height', `${available}px`);
    };
    const schedule = (): void => {
        if (frame === null)
            frame = view.requestAnimationFrame(() => {
                frame = null;
                refresh();
            });
    };
    observeUiViewport(refs.root, schedule, { signal });
    const observer = new ResizeObserver(schedule);
    observer.observe(refs.content);
    observer.observe(refs.logo);
    observer.observe(refs.recent);
    refs.root.addEventListener('transitionend', schedule, { signal });
    refs.root.addEventListener(
        'scroll',
        (event) => {
            if (event.target === refs.root || event.target === refs.content) schedule();
        },
        { signal, passive: true, capture: true }
    );
    refs.logo.addEventListener('load', schedule, { signal });
    refs.root.ownerDocument.fonts.addEventListener('loadingdone', schedule, { signal });
    view.visualViewport?.addEventListener('resize', schedule, { signal, passive: true });
    view.visualViewport?.addEventListener('scroll', schedule, { signal, passive: true });
    signal.addEventListener(
        'abort',
        () => {
            if (frame !== null) view.cancelAnimationFrame(frame);
            observer.disconnect();
        },
        { once: true }
    );
    schedule();
    return refresh;
};

interface SearchLandingFocusActions {
    onFocus(): void;
    onDismiss(): void;
}

export const bindSearchLandingFocus = (elements: SearchLandingUiRefs, input: HTMLInputElement, signal: AbortSignal, actions: SearchLandingFocusActions): void => {
    if (signal.aborted) return;
    let restoringFocus = false;
    input.addEventListener(
        'focusin',
        () => {
            if (!restoringFocus) actions.onFocus();
        },
        { signal }
    );
    elements.combobox.addEventListener(
        'keydown',
        (event) => {
            if (event.key !== 'Escape' || event.isComposing) return;
            event.preventDefault();
            restoringFocus = true;
            try {
                input.focus({ preventScroll: true });
            } finally {
                restoringFocus = false;
            }
            actions.onDismiss();
        },
        { signal }
    );
    elements.combobox.addEventListener(
        'focusout',
        createMicrotaskScheduler(
            () => {
                if (!elements.combobox.contains(input.ownerDocument.activeElement)) actions.onDismiss();
            },
            { isDisposed: () => signal.aborted, label: 'SearchLandingFocus' }
        ),
        { signal }
    );
};
