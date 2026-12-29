/* SoAI - Scrollbar-aware pane gutters for divider grips and header bands [frontend/assets/ts/core/pagepanes/dividerGutters.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { syncAttributeValue, syncStyleProperty } from '@core/dom/patching.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureInlineScrollbarGutter, measureViewportBox } from '@core/layout/elementGeometry.ts';
import { isRtl } from '@core/layout/direction.ts';

const HEADER_BAND_ATTRIBUTE = 'data-pane-header-band';
const SCROLLBAR_HOLE_ATTRIBUTE = 'data-pane-scrollbar-hole';
const HELD_ATTRIBUTE = 'data-pane-held';
const ROOM_HELD_STATES = new Set(['roomy', 'reflowing']);
const PANE_EDGE_NEUTRAL_SELECTOR = '.chat-advanced-scroll, .chat-input-area';
const PRESENTED_PAGE_SELECTOR = ':scope > .page-pane-outlet > :is(.page-content-ready, [data-page-handoff-presentation="committed"])';

const isScrollContainer = (element: Element): boolean => {
    const overflow = getComputedStyleStrict(element).overflowY;
    return overflow === 'auto' || overflow === 'scroll';
};

const reachesPaneTopEdge = (element: HTMLElement, pane: HTMLElement): boolean => {
    let top = 0;
    let left = 0;
    let node: Element | null = element;
    while (node instanceof HTMLElement && node !== pane) {
        top += node.offsetTop;
        left += node.offsetLeft;
        node = node.offsetParent;
    }
    if (node !== pane || top > 1) return false;
    const rtl = isRtl(pane);
    if (rtl ? left > 1 : pane.clientWidth - left - element.offsetWidth > 1) return false;
    const pageRoot = element.closest('[data-section]') ?? pane;
    const scrollerBox = measureViewportBox(element);
    const pageBox = measureViewportBox(pageRoot);
    return Math.abs(rtl ? scrollerBox.left - pageBox.left : scrollerBox.right - pageBox.right) <= 1;
};

const PRESENTATION_PROPERTIES = new Set(['opacity', 'transform', 'translate', 'scale']);
const PAINT_PROPERTIES = new Set(['opacity', 'color', 'background-color', 'border-color', 'border-top-color', 'border-right-color', 'border-bottom-color', 'border-left-color', 'outline-color', 'text-decoration-color', 'caret-color', 'fill', 'stroke', 'box-shadow', 'text-shadow', 'filter', 'backdrop-filter']);

const isPaintTransition = (target: Element, pseudoElement: string, property: string): boolean => {
    if (PAINT_PROPERTIES.has(property)) return true;
    return (
        property.startsWith('--') &&
        CSS.supports(
            'color',
            getComputedStyleStrict(target, pseudoElement || null)
                .getPropertyValue(property)
                .trim()
        )
    );
};

const movesPresentation = (animation: Animation): boolean => {
    if (animation.playState !== 'running' || !(animation.effect instanceof KeyframeEffect) || !Number.isFinite(animation.effect.getComputedTiming().endTime)) return false;
    if (animation instanceof CSSTransition) return PRESENTATION_PROPERTIES.has(animation.transitionProperty);
    return animation.effect.getKeyframes().some((keyframe) => Object.keys(keyframe).some((property) => PRESENTATION_PROPERTIES.has(property)));
};

const readPaneSettlement = (element: HTMLElement, pane: HTMLElement): { settled: boolean; motion: Animation[] } => {
    const motion: Animation[] = [];
    let settled = true;
    for (let node: HTMLElement | null = element; node !== null && node !== pane; node = node.parentElement) {
        const moving = node.getAnimations().filter(movesPresentation);
        if (moving.length > 0 || getComputedStyleStrict(node).opacity !== '1') settled = false;
        motion.push(...moving);
    }
    return { settled, motion };
};

class PagePaneDividerGutters {
    readonly #root: HTMLElement;
    #resizeObserver: ResizeObserver | null = null;
    #mutationObserver: MutationObserver | null = null;
    readonly #queue = new AnimationFrameRenderQueue<boolean>({
        label: 'PagePaneDividerGutters',
        merge: () => true,
        render: () => this.#refresh()
    });
    #panes: readonly HTMLElement[] = [];
    #dividers: readonly HTMLElement[] = [];
    #bandScrollers: readonly HTMLElement[] = [];
    #edgeScrollers: readonly HTMLElement[] = [];
    #observed = new Set<HTMLElement>();
    #gutterSizes = new WeakMap<Element, number>();
    readonly #runningTransitions = new Map<Element, Set<string>>();
    #awaitedMotion = new WeakSet<Animation>();
    #settlingTargets = new Set<Element>();

    constructor(root: HTMLElement) {
        this.#root = root;
    }

    #start(): void {
        const root = this.#root;
        this.#resizeObserver = new ResizeObserver((entries, observer) => {
            if (observer !== this.#resizeObserver) return;
            for (const entry of entries) {
                const gutter = measureInlineScrollbarGutter(entry);
                if (gutter !== null) this.#gutterSizes.set(entry.target, gutter);
            }
            this.#refresh();
        });
        root.addEventListener('transitionrun', this.#onMotion);
        root.addEventListener('transitionend', this.#onMotion);
        root.addEventListener('transitioncancel', this.#onMotion);
        root.addEventListener('animationend', this.#onMotion);
        this.#mutationObserver = new MutationObserver(this.#onMutations);
        this.#mutationObserver.observe(root, { childList: true, subtree: true, attributeOldValue: true, attributeFilter: ['class', 'style', 'hidden', 'dir', 'inert', 'data-pane-resizing', HELD_ATTRIBUTE, 'data-page-exiting', 'data-page-handoff-presentation'] });
        const isolationRoot = Array.from(root.ownerDocument.body.children).find((child) => child !== root && child.contains(root));
        if (isolationRoot) this.#mutationObserver.observe(isolationRoot, { attributeOldValue: true, attributeFilter: ['inert'] });
        this.#mutationObserver.observe(root.ownerDocument.documentElement, { attributeOldValue: true, attributeFilter: ['class', 'style', 'dir'] });
        this.#mutationObserver.observe(root.ownerDocument.body, { attributeOldValue: true, attributeFilter: ['class', 'style', 'dir'] });
    }

    update(panes: readonly HTMLElement[], dividers: readonly HTMLElement[]): void {
        for (const pane of this.#panes) {
            if (panes.includes(pane)) continue;
            syncAttributeValue(pane, SCROLLBAR_HOLE_ATTRIBUTE, null);
        }
        this.#panes = [...panes];
        this.#dividers = [...dividers];
        if (panes.length === 0) {
            this.#stop();
            return;
        }
        if (!this.#resizeObserver) {
            try {
                this.#start();
            } catch (error) {
                this.#stop();
                throw error;
            }
        }
        this.#schedule();
    }

    dispose(): void {
        this.#stop();
        this.#panes = [];
        this.#dividers = [];
    }

    #stop(): void {
        this.#root.removeEventListener('transitionrun', this.#onMotion);
        this.#root.removeEventListener('transitionend', this.#onMotion);
        this.#root.removeEventListener('transitioncancel', this.#onMotion);
        this.#root.removeEventListener('animationend', this.#onMotion);
        this.#runningTransitions.clear();
        this.#mutationObserver?.disconnect();
        this.#mutationObserver = null;
        this.#resizeObserver?.disconnect();
        this.#resizeObserver = null;
        this.#queue.cancel();
        this.#awaitedMotion = new WeakSet();
        this.#settlingTargets.clear();
        this.#observed.clear();
        this.#gutterSizes = new WeakMap();
        this.#edgeScrollers = [];
        this.#markBandScrollers([]);
        for (const pane of this.#panes) {
            syncAttributeValue(pane, SCROLLBAR_HOLE_ATTRIBUTE, null);
        }
    }

    readonly #schedule = (): void => {
        if (this.#resizeObserver) this.#queue.schedule(true);
    };

    readonly #onMotion = (event: Event): void => {
        if (event.target instanceof Node && this.#isContainedUpdate(event.target)) return;
        if (event instanceof TransitionEvent && event.target instanceof Element) this.#trackTransition(event.target, event);
        this.#schedule();
    };

    #trackTransition(target: Element, event: TransitionEvent): void {
        const transition = `${event.pseudoElement}|${event.propertyName}`;
        const running = this.#runningTransitions.get(target) ?? new Set<string>();
        if (event.type === 'transitionrun') running.add(transition);
        else running.delete(transition);
        if (running.size > 0) this.#runningTransitions.set(target, running);
        else this.#runningTransitions.delete(target);
    }

    readonly #onMutations = (records: readonly MutationRecord[]): void => {
        let deferred = false;
        for (const record of records) {
            if (!record.target.isConnected || this.#isContainedUpdate(record.target)) continue;
            if (record.type === 'attributes' && record.attributeName && record.target instanceof Element && record.oldValue === record.target.getAttribute(record.attributeName)) continue;
            if (record.type === 'attributes' ? record.attributeName === 'style' : !this.#isPaneStructure(record.target)) {
                deferred = true;
                continue;
            }
            this.#refresh();
            return;
        }
        if (deferred) this.#schedule();
    };

    #isSettlementMotion(target: Element, property: string): boolean {
        return PRESENTATION_PROPERTIES.has(property) && this.#settlingTargets.has(target);
    }

    #awaitSettlement(motion: readonly Animation[]): void {
        for (const animation of motion) {
            if (animation.effect instanceof KeyframeEffect && animation.effect.target !== null) this.#settlingTargets.add(animation.effect.target);
        }
        const pending = motion.filter((animation) => !this.#awaitedMotion.has(animation));
        if (pending.length === 0) return;
        for (const animation of pending) this.#awaitedMotion.add(animation);
        void Promise.allSettled(pending.map((animation) => animation.finished))
            .then(this.#schedule)
            .catch((error) => errorHandler.error('PagePaneDividerGutters', 'Pane settlement wait failed', ensureError(error)));
    }

    #isContainedUpdate(node: Node): boolean {
        return this.#edgeScrollers.some((scroller) => scroller !== node && scroller.contains(node)) || Boolean(node.parentElement?.closest(PANE_EDGE_NEUTRAL_SELECTOR));
    }

    #isPaneStructure(node: Node): boolean {
        return node === this.#root || this.#panes.some((pane) => node === pane || node.parentNode === pane || node.parentNode?.parentNode === pane);
    }

    #hasHeldLayout(): boolean {
        return this.#panes.some((pane) => {
            const held = pane.getAttribute(HELD_ATTRIBUTE);
            return held !== null && held !== 'gone';
        });
    }

    #hasRunningTransition(): boolean {
        for (const [target, running] of this.#runningTransitions) {
            for (const transition of running) {
                const separator = transition.indexOf('|');
                const property = transition.slice(separator + 1);
                if (this.#isSettlementMotion(target, property) || isPaintTransition(target, transition.slice(0, separator), property)) running.delete(transition);
            }
            if (running.size === 0 || !this.#root.contains(target) || this.#isContainedUpdate(target)) this.#runningTransitions.delete(target);
        }
        return this.#runningTransitions.size > 0;
    }

    #findEdgeScrollers(pane: HTMLElement): HTMLElement[] {
        if (!pane.isConnected) return [];
        const paneBox = measureViewportBox(pane);
        if (paneBox.width <= 0 || paneBox.height <= 0) return [];
        const horizontal = isRtl(pane) ? paneBox.left + 1 : paneBox.right - 1;
        return this.#root.ownerDocument.elementsFromPoint(horizontal, paneBox.top + paneBox.height / 2).filter((element): element is HTMLElement => element instanceof HTMLElement && element !== pane && pane.contains(element) && isScrollContainer(element));
    }

    #measureDividerGutter(divider: HTMLElement, pane: HTMLElement | undefined, observed: Set<HTMLElement>): number | null {
        if (!pane || divider.hidden || !pane.isConnected) return null;
        const paneBox = measureViewportBox(pane);
        const dividerBox = measureViewportBox(divider);
        if (paneBox.width <= 0 || dividerBox.height <= 0) return 0;
        const horizontal = isRtl(pane) ? paneBox.left + 1 : paneBox.right - 1;
        let hitTestable = false;
        let unmeasured = false;
        for (const element of this.#root.ownerDocument.elementsFromPoint(horizontal, dividerBox.top + dividerBox.height / 2)) {
            if (!(element instanceof HTMLElement) || !pane.contains(element)) continue;
            hitTestable = true;
            if (!isScrollContainer(element)) continue;
            observed.add(element);
            const gutter = this.#gutterSizes.get(element);
            if (gutter === undefined) unmeasured = true;
            else if (gutter > 0) return gutter;
        }
        return hitTestable && !unmeasured ? 0 : null;
    }

    #markBandScrollers(scrollers: readonly HTMLElement[]): void {
        for (const scroller of this.#bandScrollers) {
            if (!scrollers.includes(scroller)) syncAttributeValue(scroller, HEADER_BAND_ATTRIBUTE, null);
        }
        this.#bandScrollers = scrollers;
        for (const scroller of scrollers) syncAttributeValue(scroller, HEADER_BAND_ATTRIBUTE, 'true');
    }

    #refresh(): void {
        if (this.#root.closest('[inert]') !== null) return;
        if (this.#hasHeldLayout()) {
            for (const pane of this.#panes) {
                if (ROOM_HELD_STATES.has(pane.getAttribute(HELD_ATTRIBUTE) ?? '')) syncAttributeValue(pane, SCROLLBAR_HOLE_ATTRIBUTE, null);
            }
            return;
        }
        const observed = new Set<HTMLElement>([this.#root, ...this.#panes]);
        const edgeScrollers: HTMLElement[] = [];
        this.#settlingTargets.clear();
        const holes = new Map<HTMLElement, string | null>();
        const bandScrollers = this.#panes.flatMap((pane) => {
            const scrollers = this.#findEdgeScrollers(pane);
            edgeScrollers.push(...scrollers);
            const scroller = scrollers.find((element) => reachesPaneTopEdge(element, pane));
            const settlement = scroller === undefined ? null : readPaneSettlement(scroller, pane);
            const settled = settlement?.settled === true;
            if (settlement && !settled) this.#awaitSettlement(settlement.motion);
            const held = scroller !== undefined || (dom.resolve(PRESENTED_PAGE_SELECTOR, pane) === null && pane.hasAttribute(SCROLLBAR_HOLE_ATTRIBUTE));
            holes.set(pane, settled ? 'true' : held ? 'held' : null);
            return scroller && settled ? [scroller] : [];
        });
        for (const scroller of bandScrollers) observed.add(scroller);
        this.#edgeScrollers = edgeScrollers;
        const gutters = this.#dividers.map((divider, index) => this.#measureDividerGutter(divider, this.#panes[index], observed));
        for (const element of this.#observed) {
            if (!observed.has(element)) this.#resizeObserver?.unobserve(element);
        }
        for (const element of observed) {
            if (!this.#observed.has(element)) this.#resizeObserver?.observe(element);
        }
        this.#observed = observed;
        this.#markBandScrollers(bandScrollers);
        for (const [pane, hole] of holes) syncAttributeValue(pane, SCROLLBAR_HOLE_ATTRIBUTE, hole);
        for (let index = 0; index < this.#dividers.length; index += 1) {
            const divider = this.#dividers[index];
            const gutter = gutters[index];
            if (divider && gutter !== null && gutter !== undefined) syncStyleProperty(divider, '--page-pane-gutter-width', `${String(gutter)}px`);
        }
        if (this.#hasRunningTransition()) this.#schedule();
    }
}

export { PagePaneDividerGutters };
