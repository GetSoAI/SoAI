/* SoAI - Captured and frame-coalesced pane divider gestures [frontend/assets/ts/core/pagepanes/resizing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { dom } from '@core/dom/dom.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { syncStyleProperty } from '@core/dom/patching.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isRtl, resolveInlineArrowStep } from '@core/layout/direction.ts';
import { measureLayoutContentDimensions, measureLayoutPoint } from '@core/layout/elementGeometry.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { dispatchPaneRelayout } from '@core/layout/paneRelayout.ts';
import { LOCALIZATION_CHANGED_EVENT } from '@core/localization/runtime.ts';
import { transitions } from '@core/pagepanes/motionStage.ts';
import { PagePaneResizeGlide } from '@core/pagepanes/resizeGlide.ts';
import { PagePaneSizing } from '@core/pagepanes/resizeLayout.ts';
import { resizePanePair } from '@core/pagepanes/sizing.ts';

const PANE_VIEWPORT_WIDTH_UNIT_PROPERTIES = ['--ui-viewport-width-unit'];
const PANE_VIEWPORT_HEIGHT_UNIT_PROPERTIES = ['--ui-viewport-height-unit', '--ui-viewport-small-height-unit', '--ui-viewport-dynamic-height-unit'];

interface PaneResizeGesture {
    readonly divider: HTMLElement;
    readonly pointerId: number;
    readonly index: number;
    readonly start: number;
    readonly direction: number;
    readonly widths: readonly number[];
    readonly proportions: readonly number[];
    glideCaptured: boolean;
}

class PagePaneResizing {
    readonly sizing: PagePaneSizing;
    readonly #controller = new AbortController();
    readonly #glide = new PagePaneResizeGlide();
    readonly #queue = new AnimationFrameRenderQueue<number>({
        label: 'PagePaneResizing',
        merge: (_previous, next) => next,
        render: (position) => this.#apply(position)
    });
    #gesture: PaneResizeGesture | null = null;
    #observer: MutationObserver | null = null;
    #frozenSections: readonly HTMLElement[] = [];

    constructor(root: HTMLElement) {
        this.sizing = new PagePaneSizing(root);
        this.sizing.cancelGesture = this.cancel;
        const view = root.ownerDocument.defaultView;
        try {
            if (!view) throw new Error('Pane resizing requires an owning window');
            bindEventGroup(
                [
                    { target: root, type: 'pointerdown', listener: this.#down },
                    { target: root, type: 'pointermove', listener: this.#move },
                    { target: root, type: 'pointerup', listener: this.#up },
                    { target: root, type: 'pointercancel', listener: this.#pointerCancel },
                    { target: root, type: 'lostpointercapture', listener: this.#pointerCancel },
                    { target: root, type: 'keydown', listener: this.#key },
                    { target: root.ownerDocument, type: 'keydown', listener: this.#escape, options: true },
                    { target: root.ownerDocument, type: 'visibilitychange', listener: this.#visibility },
                    { target: view, type: 'blur', listener: this.cancel },
                    { target: view, type: 'pagehide', listener: this.cancel },
                    { target: view, type: 'resize', listener: this.cancel },
                    { target: view, type: INTERFACE_SCALE_CHANGED_EVENT, listener: this.cancel },
                    { target: view, type: LOCALIZATION_CHANGED_EVENT, listener: this.#localize }
                ],
                this.#controller.signal
            );
            this.#observer = new MutationObserver(this.#environmentChanged);
        } catch (error) {
            const failures = [ensureError(error)];
            runCleanupStepCollectingFailure(() => this.dispose(), failures);
            throwCollectedCleanupFailures(failures);
        }
    }

    #available(divider: HTMLElement): boolean {
        const { root, roots } = this.sizing;
        return root.isConnected && !root.inert && !root.closest('[inert]') && !root.hasAttribute('data-pane-reserve') && !transitions.has(root) && !divider.hidden && roots.length > 1 && roots.every((pane) => pane.isConnected && !pane.hidden && !pane.inert && !pane.hasAttribute('data-pane-held'));
    }

    #divider(event: Event): HTMLElement | null {
        const candidate = event.target instanceof Element ? event.target.closest('.page-pane-divider') : null;
        return candidate instanceof HTMLElement && this.sizing.dividers.includes(candidate) ? candidate : null;
    }

    readonly #down = (event: Event): void => {
        if (!(event instanceof PointerEvent) || event.button !== 0 || !event.isPrimary || this.#gesture) return;
        const divider = this.#divider(event);
        if (!divider || !this.#available(divider)) return;
        event.preventDefault();
        const gesture: PaneResizeGesture = { divider, pointerId: event.pointerId, index: this.sizing.dividers.indexOf(divider), start: measureLayoutPoint(event, divider).x, direction: isRtl(divider) ? -1 : 1, widths: [...this.sizing.widths], proportions: [...this.sizing.proportions], glideCaptured: false };
        try {
            divider.setPointerCapture(event.pointerId);
            this.#gesture = gesture;
            this.#observer?.observe(this.sizing.root, { attributes: true, subtree: true, attributeFilter: ['inert', 'hidden', 'data-pane-held'] });
            this.#observer?.observe(this.sizing.root.ownerDocument.documentElement, { attributes: true, attributeFilter: ['dir'] });
            divider.focus({ preventScroll: true });
            this.#freezeViewportUnits();
            this.sizing.root.setAttribute('data-pane-resizing', '');
        } catch (error) {
            this.cancel();
            errorHandler.warn('PagePaneResizing', 'Divider pointer capture failed', ensureError(error));
        }
    };

    readonly #move = (event: Event): void => {
        if (!(event instanceof PointerEvent) || event.pointerId !== this.#gesture?.pointerId) return;
        event.preventDefault();
        this.#queue.schedule(measureLayoutPoint(event, this.sizing.root).x);
    };

    #apply(position: number): void {
        try {
            const gesture = this.#gesture;
            if (!gesture) return;
            if (!this.#available(gesture.divider)) {
                this.cancel();
                return;
            }
            const widths = resizePanePair(gesture.widths, gesture.index, (position - gesture.start) * gesture.direction);
            if (!widths || widths.every((width, index) => width === this.sizing.widths[index])) return;
            if (!gesture.glideCaptured) {
                this.#glide.capture(this.sizing.root, this.sizing.roots, true);
                gesture.glideCaptured = true;
            }
            this.sizing.applyWidths(widths);
            this.#relayout();
        } catch (error) {
            const failures = [ensureError(error)];
            runCleanupStepCollectingFailure(this.cancel, failures);
            throwCollectedCleanupFailures(failures);
        }
    }

    readonly #up = (event: Event): void => {
        const gesture = this.#gesture;
        if (!(event instanceof PointerEvent) || !gesture || event.pointerId !== gesture.pointerId) return;
        event.preventDefault();
        this.#queue.cancel();
        this.#apply(measureLayoutPoint(event, this.sizing.root).x);
        if (this.#gesture !== gesture) return;
        if (this.sizing.widths.some((width, index) => width !== gesture.widths[index])) this.sizing.commitProportions(this.sizing.widths);
        this.#finish();
        this.#glide.release();
    };

    #freezeViewportUnits(): void {
        const measurements: Array<{ section: HTMLElement; width: number; height: number }> = [];
        for (const pane of this.sizing.roots) {
            const outlet = dom.resolve(':scope > .page-pane-outlet', pane);
            const section = outlet === null ? null : dom.resolve(':scope > [data-section]', outlet);
            if (!(outlet instanceof HTMLElement) || !(section instanceof HTMLElement)) continue;
            const { width, height } = measureLayoutContentDimensions(outlet);
            measurements.push({ section, width, height });
        }
        this.#frozenSections = measurements.map(({ section }) => section);
        for (const measurement of measurements) {
            for (const property of PANE_VIEWPORT_WIDTH_UNIT_PROPERTIES) syncStyleProperty(measurement.section, property, `${String(measurement.width / 100)}px`);
            for (const property of PANE_VIEWPORT_HEIGHT_UNIT_PROPERTIES) syncStyleProperty(measurement.section, property, `${String(measurement.height / 100)}px`);
        }
    }

    #releaseViewportUnits(): void {
        for (const section of this.#frozenSections) {
            for (const property of [...PANE_VIEWPORT_WIDTH_UNIT_PROPERTIES, ...PANE_VIEWPORT_HEIGHT_UNIT_PROPERTIES]) syncStyleProperty(section, property, '');
        }
        this.#frozenSections = [];
    }

    #finish(): void {
        const gesture = this.#gesture;
        this.#releaseViewportUnits();
        this.#gesture = null;
        this.#queue.cancel();
        this.#observer?.disconnect();
        this.sizing.root.removeAttribute('data-pane-resizing');
        if (gesture?.divider.hasPointerCapture(gesture.pointerId)) gesture.divider.releasePointerCapture(gesture.pointerId);
    }

    readonly cancel = (): void => {
        const gesture = this.#gesture;
        if (!gesture) return;
        const failures: Error[] = [];
        runCleanupStepCollectingFailure(() => this.#finish(), failures);
        runCleanupStepCollectingFailure(() => this.sizing.restoreProportions(gesture.proportions), failures);
        runCleanupStepCollectingFailure(() => this.#glide.cancelAnchoredControls(), failures);
        runCleanupStepCollectingFailure(this.#relayout, failures);
        this.#glide.release();
        throwCollectedCleanupFailures(failures);
    };

    readonly #pointerCancel = (event: Event): void => {
        if (event instanceof PointerEvent && event.pointerId === this.#gesture?.pointerId) this.cancel();
    };

    readonly #key = (event: Event): void => {
        if (!(event instanceof KeyboardEvent) || this.#gesture || event.altKey || event.ctrlKey || event.metaKey) return;
        const divider = this.#divider(event);
        if (!divider || !this.#available(divider)) return;
        const step = resolveInlineArrowStep(event.key, divider);
        if (step === 0 && event.key !== 'Home' && event.key !== 'End') return;
        event.preventDefault();
        const delta = event.key === 'Home' ? -Number.MAX_VALUE : event.key === 'End' ? Number.MAX_VALUE : step * (event.shiftKey ? 50 : 10);
        const widths = resizePanePair(this.sizing.widths, this.sizing.dividers.indexOf(divider), delta);
        if (!widths || widths.every((width, index) => width === this.sizing.widths[index])) return;
        this.#glide.capture(this.sizing.root, this.sizing.roots);
        this.sizing.commitProportions(widths);
        this.sizing.applyWidths(widths);
        this.#relayout();
        this.#glide.release();
    };

    readonly #relayout = (): void => {
        dispatchPaneRelayout(this.sizing.root.ownerDocument.defaultView);
        this.#glide.track();
    };

    readonly #escape = (event: Event): void => {
        if (event instanceof KeyboardEvent && event.key === 'Escape' && this.#gesture) {
            event.preventDefault();
            event.stopPropagation();
            this.cancel();
        }
    };

    readonly #visibility = (): void => {
        if (this.sizing.root.ownerDocument.hidden) this.cancel();
    };

    readonly #localize = (): void => {
        this.cancel();
        this.sizing.refreshLabels();
    };

    readonly #environmentChanged = (): void => {
        const gesture = this.#gesture;
        if (gesture && (!this.#available(gesture.divider) || gesture.direction !== (isRtl(gesture.divider) ? -1 : 1))) this.cancel();
    };

    readonly dispose = (): void => {
        const failures: Error[] = [];
        runCleanupStepCollectingFailure(this.cancel, failures);
        runCleanupStepCollectingFailure(() => this.#controller.abort(), failures);
        runCleanupStepCollectingFailure(() => this.#queue.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#glide.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#observer?.disconnect(), failures);
        this.#observer = null;
        runCleanupStepCollectingFailure(() => this.sizing.dispose(), failures);
        throwCollectedCleanupFailures(failures);
    };
}

export { PagePaneResizing };
