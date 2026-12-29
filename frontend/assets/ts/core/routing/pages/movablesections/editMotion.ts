/* SoAI - Shared routing movable layout edit-mode wiggle motion [frontend/assets/ts/core/routing/pages/movablesections/editMotion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parseMaxCssDurationMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { observePresentedElement, type PresentedElementObserver } from '@core/lifecycle/presentedElement.ts';
import type { MovableEditMotion } from '@core/routing/pages/movablesections/types.ts';

const WIGGLE_ANGLE_PROPERTY = '--movable-wiggle-angle';
const WIGGLE_DURATION_PROPERTY = '--movable-wiggle-duration';
const WIGGLE_PHASES = 4;

interface WiggleTiming {
    angle: string;
    durationMs: number;
}

class MovableEditWiggle implements MovableEditMotion {
    readonly #animations = new Map<HTMLElement, Animation>();
    readonly #observers = new Map<HTMLElement, PresentedElementObserver>();
    readonly #presented = new Set<HTMLElement>();
    readonly #held = new Set<HTMLElement>();
    #phases = new Map<HTMLElement, number>();
    #timing: WiggleTiming | null = null;
    #epoch: number | null = null;

    start(grid: HTMLElement, sections: readonly HTMLElement[]): void {
        this.#withdraw();
        this.#timing = resolveWiggleTiming(grid);
        this.#phases = new Map(sections.map((section, index): [HTMLElement, number] => [section, index]));
        if (!this.#timing) return;
        const startedAt = grid.ownerDocument.timeline.currentTime;
        this.#epoch = typeof startedAt === 'number' ? startedAt : null;
        for (const section of sections)
            this.#observers.set(
                section,
                observePresentedElement(section, null, (presented: boolean): void => this.#present(section, presented))
            );
    }

    stop(): void {
        this.#timing = null;
        this.#withdraw();
        this.#held.clear();
        for (const [section, animation] of this.#animations) this.#settle(section, animation);
    }

    readonly pause = (section: HTMLElement): void => {
        this.#held.add(section);
        this.#cancel(section);
    };

    readonly resume = (section: HTMLElement): void => {
        this.#held.delete(section);
        this.#play(section);
    };

    dispose(): void {
        this.#timing = null;
        this.#withdraw();
        this.#held.clear();
        for (const animation of this.#animations.values()) animation.cancel();
        this.#animations.clear();
        this.#phases.clear();
    }

    #withdraw(): void {
        for (const observer of this.#observers.values()) observer.dispose();
        this.#observers.clear();
        this.#presented.clear();
    }

    #present(section: HTMLElement, presented: boolean): void {
        if (!this.#timing) return;
        if (presented) this.#presented.add(section);
        else this.#presented.delete(section);
        this.#play(section);
    }

    #cancel(section: HTMLElement): void {
        this.#animations.get(section)?.cancel();
        this.#animations.delete(section);
    }

    #play(section: HTMLElement): void {
        const timing = this.#timing;
        this.#cancel(section);
        if (!timing || !this.#presented.has(section) || this.#held.has(section) || !section.isConnected) return;
        const phase = this.#phases.get(section) ?? 0;
        const animation = section.animate({ rotate: ['0deg', timing.angle, '0deg', `calc(${timing.angle} * -1)`, '0deg'] }, { duration: timing.durationMs, delay: ((phase % WIGGLE_PHASES) * timing.durationMs) / WIGGLE_PHASES, iterations: Infinity, direction: phase % 2 === 0 ? 'normal' : 'reverse', easing: 'ease-in-out' });
        if (this.#epoch !== null) animation.startTime = this.#epoch;
        this.#animations.set(section, animation);
    }

    #settle(section: HTMLElement, animation: Animation): void {
        const iteration = animation.effect?.getComputedTiming().currentIteration ?? null;
        if (iteration === null || !animation.effect) {
            this.#cancel(section);
            return;
        }
        animation.effect.updateTiming({ iterations: iteration + 1 });
        animation.addEventListener(
            'finish',
            (): void => {
                if (this.#animations.get(section) !== animation) return;
                this.#animations.delete(section);
                animation.cancel();
            },
            { once: true }
        );
    }
}

const resolveWiggleTiming = (grid: HTMLElement): WiggleTiming | null => {
    const style = getComputedStyleStrict(grid);
    const angle = style.getPropertyValue(WIGGLE_ANGLE_PROPERTY).trim();
    const durationMs = scaleAnimationDurationMs(parseMaxCssDurationMs(style.getPropertyValue(WIGGLE_DURATION_PROPERTY)), grid);
    return angle && durationMs > 0 ? { angle, durationMs } : null;
};

export { MovableEditWiggle };
