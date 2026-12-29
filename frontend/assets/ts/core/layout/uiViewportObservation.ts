/* SoAI - UI viewport observation and batched synchronous pane reconciliation [frontend/assets/ts/core/layout/uiViewportObservation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { measureLayoutBox, measureUiViewport, resolveUiViewportElement } from '@core/layout/elementGeometry.ts';
import { ElementResizeRedrawWatcher } from '@core/layout/elementResizeRedraw.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { PANE_RELAYOUT_EVENT } from '@core/layout/paneRelayout.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';

interface PaneRelayoutGroup {
    readonly watchers: Set<ElementResizeRedrawWatcher>;
    readonly reconcile: () => void;
}

const paneRelayoutGroups = new WeakMap<Window, PaneRelayoutGroup>();

const reconcilePaneRelayout = (watchers: ReadonlySet<ElementResizeRedrawWatcher>): void => {
    const redraws = Array.from(watchers, (watcher) => watcher.prepareRefresh());
    const failures: Error[] = [];
    for (const redraw of redraws) if (redraw) runCleanupStepCollectingFailure(redraw, failures);
    throwCollectedCleanupFailures(failures);
};

const joinPaneRelayout = (view: Window, watcher: ElementResizeRedrawWatcher): (() => void) => {
    let group = paneRelayoutGroups.get(view);
    if (group === undefined) {
        const watchers = new Set<ElementResizeRedrawWatcher>();
        group = { watchers, reconcile: () => reconcilePaneRelayout(watchers) };
        paneRelayoutGroups.set(view, group);
        view.addEventListener(PANE_RELAYOUT_EVENT, group.reconcile);
    }
    const joined = group;
    joined.watchers.add(watcher);
    return (): void => {
        if (!joined.watchers.delete(watcher) || joined.watchers.size > 0) return;
        view.removeEventListener(PANE_RELAYOUT_EVENT, joined.reconcile);
        paneRelayoutGroups.delete(view);
    };
};

const observeUiViewport = (scope: HTMLElement, listener: () => void, options: AddEventListenerOptions = {}): (() => void) => {
    if (options.signal?.aborted) return (): void => {};
    const view = scope.ownerDocument.defaultView;
    if (!view) throw new Error('UI viewport observation requires a document window');
    const watcher = new ElementResizeRedrawWatcher({
        measureDimensions: (element) => {
            const box = measureLayoutBox(element);
            return element.isConnected && box.width > 0 && box.height > 0 ? measureUiViewport(element) : { width: 0, height: 0 };
        },
        tolerancePixels: 0,
        resolveViewport: resolveUiViewportElement
    });
    let releaseEvents: (() => void) | null = null;
    let leavePaneRelayout: (() => void) | null = null;
    const cleanup = (): void => {
        const failures: Error[] = [];
        options.signal?.removeEventListener('abort', cleanup);
        runCleanupStepCollectingFailure(() => watcher.disconnect(), failures);
        runCleanupStepCollectingFailure(() => releaseEvents?.(), failures);
        runCleanupStepCollectingFailure(() => leavePaneRelayout?.(), failures);
        releaseEvents = null;
        leavePaneRelayout = null;
        throwCollectedCleanupFailures(failures);
    };
    const schedule = (): void => watcher.scheduleRedraw();
    const refresh = (): void => watcher.refresh();
    try {
        watcher.observe(scope, listener);
        releaseEvents = bindEventGroup([{ target: view, type: 'resize', listener: schedule, options }, { target: view, type: 'orientationchange', listener: schedule, options }, { target: view, type: INTERFACE_SCALE_CHANGED_EVENT, listener: schedule, options }, { target: scope.ownerDocument, type: 'fullscreenchange', listener: refresh, options }, ...(view.visualViewport ? [{ target: view.visualViewport, type: 'resize', listener: schedule, options }] : [])]);
        leavePaneRelayout = joinPaneRelayout(view, watcher);
        options.signal?.addEventListener('abort', cleanup, { once: true });
        if (options.signal?.aborted) cleanup();
        else watcher.refresh();
    } catch (error) {
        const failures = [ensureError(error)];
        runCleanupStepCollectingFailure(cleanup, failures);
        throwCollectedCleanupFailures(failures);
    }
    return cleanup;
};

export { observeUiViewport };
