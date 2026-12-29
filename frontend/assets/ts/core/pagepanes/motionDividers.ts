/* SoAI - Pane separator surfaces synchronized with moving pane seams [frontend/assets/ts/core/pagepanes/motionDividers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolvePagePaneShiftFrame, stagePagePaneAnimation } from '@core/pagepanes/motionAnimations.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { paneSizing } from '@core/pagepanes/resizeLayout.ts';
import { applyPagePaneSplit, sharesPagePaneLayoutClock, type PagePaneTransition } from '@core/pagepanes/motionStage.ts';
import type { PagePaneSpan } from '@core/pagepanes/motionWindows.ts';

interface PagePaneWindowPlan {
    readonly origin: PagePaneSpan;
    readonly target: PagePaneSpan;
}

const dividerWidth = (first: PagePaneSpan, second: PagePaneSpan, rtl: boolean): number => Math.max(0, rtl ? first.left - second.right : second.left - first.right);

const dividerFrame = (first: PagePaneSpan, second: PagePaneSpan, reference: number, width: number, rtl: boolean, layoutClocked: boolean): Keyframe => {
    const left = rtl ? second.right : first.right;
    const visibleWidth = dividerWidth(first, second, rtl);
    return resolvePagePaneShiftFrame((rtl ? left + visibleWidth : left) - reference, width > 0 ? visibleWidth / width : 0, layoutClocked);
};

const animatePagePaneDividers = (transition: PagePaneTransition, plans: ReadonlyMap<HTMLElement, PagePaneWindowPlan>, timing: KeyframeAnimationOptions, rtl: boolean): void => {
    const sizing = paneSizing.get(transition.container);
    if (!sizing) return;
    for (let index = 0; index < sizing.dividers.length; index += 1) {
        const divider = sizing.dividers[index];
        const first = sizing.roots[index];
        const second = sizing.roots[index + 1];
        if (divider && first && second) transition.dividers.set(divider, [first, second]);
    }
    const moving = Array.from(transition.dividers).flatMap(([divider, [first, second]]) => {
        const firstPlan = plans.get(first);
        const secondPlan = plans.get(second);
        return firstPlan && secondPlan && divider.isConnected ? [{ divider, firstPlan, secondPlan }] : [];
    });
    for (const { divider } of moving) {
        divider.setAttribute('data-pane-divider-moving', '');
        divider.hidden = false;
    }
    const measured = moving.map((plan) => ({ ...plan, box: measureLayoutBox(plan.divider) }));
    const layoutClocked = sharesPagePaneLayoutClock(transition);
    for (const { divider, firstPlan, secondPlan, box } of measured) {
        const reference = rtl ? box.right : box.left;
        stagePagePaneAnimation(transition.choreography, divider, [dividerFrame(firstPlan.origin, secondPlan.origin, reference, box.width, rtl, layoutClocked), dividerFrame(firstPlan.target, secondPlan.target, reference, box.width, rtl, layoutClocked)], timing);
    }
    applyPagePaneSplit(transition.container, transition.exiting);
};

export { animatePagePaneDividers };
