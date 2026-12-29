/* SoAI - Hardware page memory swap process handoff motion [frontend/assets/ts/pages/hardware/widgets/memoryswap/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';

const EXIT_DURATION_MS = 200;
const EXIT_STAGGER_MS = 35;
const ENTER_DURATION_MS = 520;
const ENTER_STAGGER_MS = 60;
const FILL_DURATION_MS = 760;
const EXIT_EASING = 'cubic-bezier(0.4, 0, 1, 1)';
const ENTER_EASING = 'cubic-bezier(0.16, 1, 0.3, 1)';
const SETTLED_FRAME: Keyframe = { opacity: 1, translate: '0 0', filter: 'blur(0)' };

const resolveHandoffTargets = (section: HTMLElement): Element[] => dom.resolveAll('.hardware-memory-swap-processes-metric, .hardware-memory-swap-process-row, .hardware-memory-swap-status', section);

const settle = async (animations: Animation[]): Promise<void> => {
    await Promise.allSettled(animations.map(async (animation) => await animation.finished));
};

const playProcessHandoff = async (section: HTMLElement, render: () => void, isCurrent: () => boolean): Promise<void> => {
    const exitDuration = scaleAnimationDurationMs(EXIT_DURATION_MS, section);
    if (exitDuration === 0 || typeof section.animate !== 'function') {
        render();
        return;
    }
    const exiting = resolveHandoffTargets(section).map((target, index) => target.animate([{ opacity: 0, translate: '0 -0.25rem', filter: 'blur(4px)' }], { duration: exitDuration, delay: scaleAnimationDurationMs(index * EXIT_STAGGER_MS, section), easing: EXIT_EASING, fill: 'forwards' }));
    await settle(exiting);
    if (!isCurrent()) return;
    render();
    for (const [index, target] of resolveHandoffTargets(section).entries()) {
        const delay = scaleAnimationDurationMs(index * ENTER_STAGGER_MS, section);
        const stale = target.getAnimations();
        target.animate([{ opacity: 0, translate: '0 0.375rem', filter: 'blur(4px)' }, SETTLED_FRAME], { duration: scaleAnimationDurationMs(ENTER_DURATION_MS, section), delay, easing: ENTER_EASING, fill: 'backwards' });
        for (const animation of stale) animation.cancel();
        const fill = dom.resolve('.hardware-memory-swap-process-fill', target);
        if (fill) fill.animate([{ scale: '0 1' }, { scale: `${getComputedStyle(fill).getPropertyValue('--memory-swap-process-fill-scale').trim()} 1` }], { duration: scaleAnimationDurationMs(FILL_DURATION_MS, section), delay, easing: ENTER_EASING, fill: 'backwards' });
    }
    for (const animation of exiting) animation.cancel();
};

export { playProcessHandoff };
