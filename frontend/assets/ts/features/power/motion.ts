/* SoAI - Finite power mode surface motion [frontend/assets/ts/features/power/motion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { requireRootHTMLElement } from '@core/dom/typedElementResolver.ts';
import { animateWithPresenceTokens, resolveNavigationBackEnterMotions, resolveNavigationBackExitMotions, type NavigationBackGlyphMotion, type PresenceTokenPhase } from '@core/layout/header/navigationBackButton.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';

class PowerModeMotion {
    readonly #animations = new Set<Animation>();
    readonly #exitScope = new LifecycleScope();

    #animate(element: HTMLElement, frames: Keyframe[], phase: PresenceTokenPhase): Animation | null {
        const animation = animateWithPresenceTokens(element, frames, phase);
        if (!animation) return null;
        this.#animations.add(animation);
        const forget = (): void => {
            this.#animations.delete(animation);
        };
        animation.addEventListener('cancel', forget, { once: true });
        if (phase === 'enter') animation.addEventListener('finish', forget, { once: true });
        return animation;
    }

    enter(modal: HTMLElement): void {
        this.stop();
        this.#animate(requireRootHTMLElement(modal, '.modal-overlay', 'Power backdrop'), [{ backdropFilter: 'grayscale(0)' }, { backdropFilter: 'grayscale(1)' }], 'enter');
        this.#animate(requireRootHTMLElement(modal, '.power-mode-surface', 'Power surface'), [{ opacity: 0 }, { opacity: 1 }], 'enter');
        for (const glyph of resolveNavigationBackEnterMotions(modal)) this.#animate(glyph.element, glyph.frames, 'enter');
        const chooser = requireRootHTMLElement(modal, '.power-mode-chooser', 'Power chooser');
        this.#animate(
            chooser,
            [
                { opacity: 0, transform: 'translateY(var(--space-2))' },
                { opacity: 1, transform: 'none' }
            ],
            'enter'
        );
    }

    async exit(modal: HTMLElement): Promise<void> {
        const surface = requireRootHTMLElement(modal, '.power-mode-surface', 'Power surface');
        const chooser = requireRootHTMLElement(modal, '.power-mode-chooser', 'Power chooser');
        const view = modal.ownerDocument.defaultView;
        if (!view) throw new Error('Power mode requires an owning window');
        const targets: NavigationBackGlyphMotion[] = [surface, chooser].map((element) => {
            const style = view.getComputedStyle(element);
            return {
                element,
                frames: [
                    { opacity: style.opacity, transform: style.transform },
                    { opacity: '0', transform: style.transform }
                ]
            };
        });
        targets.push(...resolveNavigationBackExitMotions(modal));
        const backdrop = requireRootHTMLElement(modal, '.modal-overlay', 'Power backdrop');
        const backdropFrames = [{ backdropFilter: view.getComputedStyle(backdrop).backdropFilter }, { backdropFilter: 'grayscale(0)' }];
        this.stop();
        const run = this.#exitScope.begin('power-exit-superseded');
        const animations = [this.#animate(backdrop, backdropFrames, 'exit'), ...targets.map((target) => this.#animate(target.element, target.frames, 'exit'))].filter((animation): animation is Animation => animation !== null);
        try {
            await waitForElementAnimations(modal, { ensureStarted: false, signal: run.signal, animations });
        } catch (error) {
            if (!isAbortError(error)) throw ensureError(error);
        }
    }

    remainingMs(): number {
        let remaining = 0;
        for (const animation of this.#animations) {
            const endTime = animation.effect?.getComputedTiming().endTime;
            const currentTime = animation.currentTime;
            if (typeof endTime === 'number' && typeof currentTime === 'number') remaining = Math.max(remaining, endTime - currentTime);
        }
        return remaining;
    }

    stop(): void {
        this.#exitScope.abort('power-motion-stop');
        for (const animation of this.#animations) animation.cancel();
        this.#animations.clear();
    }
}

export { PowerModeMotion };
