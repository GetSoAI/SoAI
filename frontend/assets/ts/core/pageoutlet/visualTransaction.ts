/* SoAI - Shared page outlet visual transaction [frontend/assets/ts/core/pageoutlet/visualTransaction.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ResourceTracker } from '@core/resourcetracker/service.ts';
import { dom } from '@core/dom/dom.ts';
import { awaitPresentationFrame } from '@core/runtime/animationFrames.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { PAGE_CONTENT_READY, PAGE_EXITING_ATTRIBUTE, PAGE_HANDOFF_PRESENTATION_ATTRIBUTE, PAGE_TRANSITIONING_IN, PAGE_TRANSITION_MODE_ATTRIBUTE, isReduceMotionsEnabled, resolveActiveSection, resolveReadySection, requirePageTransitionSurface, waitForElementAnimations } from '@core/pageTransitions.ts';
import { DelayedPageOutletLoading } from '@core/pageoutlet/delayedLoading.ts';
import { startPageExitAnimations } from '@core/pageoutlet/exitAnimation.ts';
import { blockPageContentInput, setPageContentReady } from '@core/layout/pageContentInteractivity.ts';
import { observePageSectionInteractivity } from '@core/pageoutlet/sectionInteractivity.ts';

interface PageOutletVisualTransactionOptions {
    resources: ResourceTracker;
    setReady(): void;
    restoreState(): void;
    showLoading(label: string | null, detail: string | null, delayed: boolean): void;
}

class PageOutletVisualTransaction {
    #container: HTMLElement | null = null;
    #activeToken: symbol | null = null;
    #releaseRetainedInput: (() => void) | null = null;
    #presentedReplacement: Element | null = null;
    #exitingSection: Element | null = null;
    #exitEpoch: symbol | null = null;
    #exitTask: Promise<void> | null = null;
    #exitAnimations: Animation[] = [];
    #delayedLoading: DelayedPageOutletLoading;
    #setReady: () => void;
    readonly #restoreState: () => void;
    #resources: ResourceTracker;
    #stopSectionInteractivity: (() => void) | null = null;

    constructor(options: PageOutletVisualTransactionOptions) {
        this.#setReady = options.setReady;
        this.#restoreState = options.restoreState;
        this.#resources = options.resources;
        this.#delayedLoading = new DelayedPageOutletLoading({
            resources: options.resources,
            showLoading: options.showLoading
        });
    }

    setContainer(container: HTMLElement): void {
        this.cancel();
        this.#container = container;
        if (this.#stopSectionInteractivity) {
            this.#stopSectionInteractivity();
            this.#resources.untrack(this.#stopSectionInteractivity);
        }
        this.#stopSectionInteractivity = this.#resources.track(observePageSectionInteractivity(container));
    }

    begin(): symbol {
        this.supersede();
        const token = Symbol('page-visual-transaction');
        this.#activeToken = token;
        return token;
    }

    supersede(token: symbol | null = null): void {
        if (token !== null && this.#activeToken !== token) {
            return;
        }
        this.#activeToken = null;
        this.#releaseHandoffPresentation();
        this.#delayedLoading.cancel();
        this.#adoptHiddenMountedSection();
    }

    retainCurrentPresentation(token: symbol): boolean {
        if (this.#activeToken !== token) return false;
        const section = resolveReadySection(this.#requireContainer());
        if (!section) return false;
        this.#releaseRetainedInput ??= blockPageContentInput(section);
        return true;
    }

    presentReplacement(token: symbol): void {
        if (this.#activeToken !== token || !this.#releaseRetainedInput) return;
        const section = resolveActiveSection(this.#requireContainer());
        if (!section) return;
        setPageContentReady(section, false);
        const transitionSurface = requirePageTransitionSurface(section);
        if (transitionSurface.mode === 'surface') section.setAttribute(PAGE_TRANSITION_MODE_ATTRIBUTE, 'surface');
        section.setAttribute(PAGE_HANDOFF_PRESENTATION_ATTRIBUTE, 'committed');
        this.#presentedReplacement = section;
    }

    #releaseHandoffPresentation(): void {
        this.#releaseRetainedInput?.();
        this.#releaseRetainedInput = null;
        this.#presentedReplacement?.setAttribute(PAGE_HANDOFF_PRESENTATION_ATTRIBUTE, 'settled');
        this.#presentedReplacement?.removeAttribute(PAGE_TRANSITION_MODE_ATTRIBUTE);
        this.#presentedReplacement = null;
    }

    showPreparationLoading(token: symbol): void {
        if (this.#activeToken === token) this.#delayedLoading.schedule();
    }

    async preparePageExit(token: symbol): Promise<void> {
        if (this.#activeToken !== token) {
            return;
        }
        const section = resolveActiveSection(this.#requireContainer());
        if (!section) {
            return;
        }
        const pending = this.#exitingSection === section ? this.#exitTask : null;
        if (pending) {
            await pending;
            return;
        }
        const epoch = Symbol('page-exit');
        this.#exitingSection = section;
        this.#exitEpoch = epoch;
        const task = this.#runPageExit(section, epoch);
        this.#exitTask = task;
        try {
            await task;
        } catch (error) {
            if (this.#exitTask === task) {
                this.#exitTask = null;
            }
            if (this.#activeToken !== token) {
                return;
            }
            throw ensureError(error);
        }
    }

    commit(token: symbol): void {
        if (this.#activeToken !== token) {
            return;
        }
        this.#activeToken = null;
        if (this.#presentedReplacement) setPageContentReady(this.#presentedReplacement, true);
        this.#releaseHandoffPresentation();
        this.#clearExitState();
        this.#delayedLoading.cancel();
        this.#setReady();
    }

    async revealEnteredPage(token: symbol): Promise<void> {
        if (this.#activeToken !== token) {
            return;
        }
        const container = this.#requireContainer();
        const section = resolveActiveSection(container);
        if (!section) {
            throw new Error('Page enter animation requires a mounted page section');
        }
        this.#clearExitState();
        if (section === this.#presentedReplacement) {
            section.classList.add(PAGE_CONTENT_READY);
            setPageContentReady(section, true);
            if (!isReduceMotionsEnabled()) {
                await waitForElementAnimations(requirePageTransitionSurface(section).surface, { requireAnimation: true });
                if (this.#activeToken !== token) return;
            }
            this.#revealSection(section);
            return;
        }
        section.classList.remove(PAGE_CONTENT_READY, PAGE_TRANSITIONING_IN);
        const transitionSurface = requirePageTransitionSurface(section);
        if (transitionSurface.mode === 'surface') {
            section.setAttribute(PAGE_TRANSITION_MODE_ATTRIBUTE, 'surface');
        } else {
            section.removeAttribute(PAGE_TRANSITION_MODE_ATTRIBUTE);
        }
        this.#delayedLoading.cancel();
        this.#setReady();
        if (isReduceMotionsEnabled()) {
            this.#revealSection(section);
            return;
        }
        section.classList.add(PAGE_TRANSITIONING_IN);
        await awaitPresentationFrame(null, 'Page reveal presentation aborted.');
        if (this.#activeToken !== token) {
            return;
        }
        section.classList.add(PAGE_CONTENT_READY);
        try {
            await waitForElementAnimations(transitionSurface.surface, { requireAnimation: true });
        } catch (error) {
            if (this.#activeToken !== token) {
                return;
            }
            throw ensureError(error);
        }
        if (this.#activeToken !== token) {
            return;
        }
        this.#revealSection(section);
    }

    completeRevealAfterFailure(token: symbol): void {
        if (this.#activeToken !== token) return;
        const section = resolveActiveSection(this.#requireContainer());
        if (!section) throw new Error('Page reveal recovery requires a mounted page section');
        this.#clearExitState();
        this.#revealSection(section);
    }

    fail(token: symbol): boolean {
        if (this.#activeToken !== token) {
            return false;
        }
        this.#activeToken = null;
        const replacementPresented = this.#presentedReplacement !== null;
        this.#releaseHandoffPresentation();
        this.#delayedLoading.cancel();
        if (replacementPresented) this.#clearExitState();
        else {
            this.#restoreExitingSection();
            this.#restoreState();
        }
        return replacementPresented;
    }

    cancel(token: symbol | null = null, hasCurrentPage = true): void {
        if (token !== null && this.#activeToken !== token) {
            return;
        }
        this.#activeToken = null;
        this.#releaseHandoffPresentation();
        this.#delayedLoading.cancel();
        if (!hasCurrentPage) {
            this.#clearExitState();
            this.#restoreState();
            return;
        }
        this.#restoreExitingSection();
        this.#setReady();
    }

    #requireContainer(): HTMLElement {
        if (!this.#container) {
            throw new Error('PageOutlet visual transaction requires a container');
        }
        return this.#container;
    }

    async #runPageExit(section: Element, epoch: symbol): Promise<void> {
        if (isReduceMotionsEnabled() || section.ownerDocument.visibilityState === 'hidden') {
            this.#applyExitedSectionState(section, epoch);
            return;
        }
        const panel = dom.resolve(':scope > .page-header-panel', section);
        const surface = panel ? requirePageTransitionSurface(section).surface : section;
        const animations = startPageExitAnimations(surface, surface === section ? null : panel);
        this.#exitAnimations = animations;
        section.setAttribute(PAGE_EXITING_ATTRIBUTE, 'true');
        try {
            await waitForElementAnimations(surface, { ensureStarted: false, requireAnimation: true, animations });
        } catch (error) {
            if (this.#exitEpoch !== epoch) {
                return;
            }
            errorHandler.warn('PageOutlet', 'Page exit animation failed', ensureError(error));
        } finally {
            if (this.#exitAnimations === animations) {
                this.#exitAnimations = [];
            }
            for (const animation of animations) animation.cancel();
            if (this.#exitEpoch === epoch) section.removeAttribute(PAGE_EXITING_ATTRIBUTE);
        }
        this.#applyExitedSectionState(section, epoch);
    }

    #applyExitedSectionState(section: Element, epoch: symbol): void {
        if (this.#exitEpoch !== epoch) {
            return;
        }
        section.classList.remove(PAGE_CONTENT_READY, PAGE_TRANSITIONING_IN);
    }

    #clearExitState(): void {
        for (const animation of this.#exitAnimations) animation.cancel();
        this.#exitingSection?.removeAttribute(PAGE_EXITING_ATTRIBUTE);
        this.#exitingSection = null;
        this.#exitEpoch = null;
        this.#exitTask = null;
        this.#exitAnimations = [];
    }

    #revealMountedSection(): void {
        const mounted = this.#container ? resolveActiveSection(this.#container) : null;
        if (!mounted || mounted === this.#exitingSection) {
            return;
        }
        this.#revealSection(mounted);
    }

    #adoptHiddenMountedSection(): void {
        const mounted = this.#container ? resolveActiveSection(this.#container) : null;
        if (!mounted || mounted === this.#exitingSection) return;
        if (mounted.classList.contains(PAGE_CONTENT_READY) && !mounted.classList.contains(PAGE_TRANSITIONING_IN)) return;
        this.#clearExitState();
        this.#exitingSection = mounted;
        this.#exitEpoch = Symbol('page-exit-superseded');
        this.#exitTask = Promise.resolve();
        mounted.classList.remove(PAGE_CONTENT_READY, PAGE_TRANSITIONING_IN);
        mounted.removeAttribute(PAGE_TRANSITION_MODE_ATTRIBUTE);
    }

    #revealSection(section: Element): void {
        section.classList.add(PAGE_CONTENT_READY);
        section.classList.remove(PAGE_TRANSITIONING_IN);
        if (section !== this.#presentedReplacement) {
            section.removeAttribute(PAGE_TRANSITION_MODE_ATTRIBUTE);
        }
    }

    #restoreExitingSection(): void {
        const section = this.#exitingSection;
        this.#clearExitState();
        if (section) {
            this.#revealSection(section);
        }
        this.#revealMountedSection();
    }
}

export { PageOutletVisualTransaction };
