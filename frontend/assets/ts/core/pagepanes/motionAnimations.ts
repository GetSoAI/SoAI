/* SoAI - Owned staging, crossfades and cancellation of pane transition animations [frontend/assets/ts/core/pagepanes/motionAnimations.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { runCleanupStepCollectingFailure } from '@core/lifecycle/cleanup.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { resolveCanvasRenderPixelRatio } from '@core/layout/canvasGeometry.ts';

const PAGE_PANE_CROSSFADE_END = 0.4;

const holdPagePaneAnimation = (animations: Animation[], animation: Animation): void => {
    animations.push(animation);
    animation.pause();
    animation.currentTime = 0;
};

const stagePagePaneAnimation = (animations: Animation[], target: Element, keyframes: Keyframe[], timing: KeyframeAnimationOptions): void => holdPagePaneAnimation(animations, target.animate(keyframes, timing));

const resolvePagePaneShiftFrame = (shift: number, stretch: number | null, layoutClocked: boolean): Keyframe => {
    if (!layoutClocked) return stretch === null ? { translate: `${String(shift)}px 0` } : { translate: `${String(shift)}px 0`, scale: `${String(stretch)} 1` };
    const frame: Keyframe = { '--page-pane-shift': `${String(shift)}px`, translate: 'var(--page-pane-shift) 0' };
    return stretch === null ? frame : { ...frame, '--page-pane-stretch': String(stretch), scale: 'var(--page-pane-stretch) 1' };
};

interface PagePaneSurfaceRoll {
    readonly height: number;
    readonly timing: KeyframeAnimationOptions;
}

const resolvePagePanePixelTiming = (target: Element, pixels: number, timing: KeyframeAnimationOptions): KeyframeAnimationOptions => {
    const steps = Math.round(pixels * resolveCanvasRenderPixelRatio(target));
    const duration = typeof timing.duration === 'number' ? timing.duration : 0;
    if (steps < 1 || duration <= 0) return timing;
    const probe = new Animation(new KeyframeEffect(null, null, { duration, easing: timing.easing ?? 'linear' }), null);
    const points = ['0 0%'];
    let reached = 0;
    for (let time = 1; time < duration; time += 1) {
        probe.currentTime = time;
        const step = Math.round((probe.effect?.getComputedTiming().progress ?? 0) * steps);
        if (step === reached) continue;
        const position = `${String((time / duration) * 100)}%`;
        points.push(`${String(reached / steps)} ${position}`, `${String(step / steps)} ${position}`);
        reached = step;
    }
    if (reached !== steps) points.push(`${String(reached / steps)} 100%`);
    points.push('1 100%');
    return { ...timing, easing: `linear(${points.join(', ')})` };
};

const stagePagePaneSurfaceRoll = (animations: Animation[], surface: Element, direction: 'up' | 'down', timing: KeyframeAnimationOptions): PagePaneSurfaceRoll | null => {
    const { height } = measureLayoutBox(surface);
    if (height <= 0) return null;
    const roll = { height, timing: resolvePagePanePixelTiming(surface, height, timing) };
    const offsets = direction === 'down' ? [-height, 0] : [0, -height];
    stagePagePaneAnimation(
        animations,
        surface,
        offsets.map((offset) => ({ transform: `translateY(${String(offset)}px)` })),
        { ...roll.timing, pseudoElement: '::before' }
    );
    return roll;
};

const stagePagePaneCrossfade = (animations: Animation[], target: Element, opacities: readonly [number, number, number], timing: KeyframeAnimationOptions, easing: string): void => {
    const [start, crossfaded, end] = opacities;
    stagePagePaneAnimation(
        animations,
        target,
        [
            { offset: 0, opacity: start, easing },
            { offset: PAGE_PANE_CROSSFADE_END, opacity: crossfaded, easing },
            { offset: 1, opacity: end }
        ],
        { ...timing, easing: 'linear' }
    );
};

const launchPagePaneAnimations = (animations: readonly Animation[]): void => {
    for (const animation of animations) {
        if (animation.playState === 'running') {
            animation.pause();
            animation.currentTime = 0;
        }
        if (animation.playState === 'paused') animation.play();
    }
};

const cancelPagePaneAnimations = (animations: Animation[], failures: Error[]): void => {
    if (animations.length === 0) return;
    const pending = animations.splice(0);
    terminateHandledPromise(Promise.allSettled(pending.map((animation) => animation.finished)));
    for (const animation of pending) runCleanupStepCollectingFailure(() => animation.cancel(), failures);
};

export { PAGE_PANE_CROSSFADE_END, holdPagePaneAnimation, stagePagePaneAnimation, resolvePagePaneShiftFrame, stagePagePaneCrossfade, stagePagePaneSurfaceRoll, launchPagePaneAnimations, cancelPagePaneAnimations };
export type { PagePaneSurfaceRoll };
