/* SoAI - Hold new motion on its first keyframe until animation frames arrive at a steady cadence [frontend/assets/ts/core/animations/steadyFrameStart.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const ON_TIME_FRAME_GAP_MS = 34;
const STEADY_CADENCE_GAP_DIVISOR = 4;
const MAX_HELD_FRAMES = 4;

interface HeldStarts {
    readonly animations: Set<Animation>;
    previousFrameTime: number | null;
    previousFrameGap: number | null;
    heldFrames: number;
}

const heldStarts = new Map<Window, HeldStarts>();

const releaseOnSteadyFrame = (windowRef: Window, held: HeldStarts, frameTime: number): void => {
    const frameGap = held.previousFrameTime === null ? null : frameTime - held.previousFrameTime;
    const previousFrameGap = held.previousFrameGap;
    const steady = frameGap !== null && (frameGap <= ON_TIME_FRAME_GAP_MS || (previousFrameGap !== null && Math.abs(frameGap - previousFrameGap) * STEADY_CADENCE_GAP_DIVISOR <= previousFrameGap));
    held.heldFrames += 1;
    if (!steady && held.heldFrames < MAX_HELD_FRAMES) {
        held.previousFrameTime = frameTime;
        held.previousFrameGap = frameGap;
        windowRef.requestAnimationFrame((time) => releaseOnSteadyFrame(windowRef, held, time));
        return;
    }
    heldStarts.delete(windowRef);
    for (const animation of held.animations) {
        if (animation.playState === 'paused') animation.play();
    }
};

const startAnimationOnSteadyFrame = (windowRef: Window, animation: Animation): void => {
    animation.pause();
    const queued = heldStarts.get(windowRef);
    if (queued) {
        queued.animations.add(animation);
        return;
    }
    const held: HeldStarts = { animations: new Set([animation]), previousFrameTime: null, previousFrameGap: null, heldFrames: 0 };
    heldStarts.set(windowRef, held);
    windowRef.requestAnimationFrame((time) => releaseOnSteadyFrame(windowRef, held, time));
};

export { startAnimationOnSteadyFrame };
