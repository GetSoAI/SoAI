/* SoAI - Coordinated inline activity and header layout motion [frontend/assets/ts/features/chat/message/messageview/inlineActivityLayoutMotion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { animatePresenceMorph, isPresenceAnimating, isPresenceMorphing, measurePresenceSize, stopPresenceAnimation, type PresenceSize } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { cancelHeaderMotion } from '@features/chat/message/messageview/inlineActivityHeaderMotion.ts';
import { resolveHeaderChildren } from '@features/chat/message/messageview/inlineActivityHeaderChildrenDomOps.ts';

const ACTION_MOTION = 'activity-action-position';

interface InlineActivityLayoutOptions {
    captureHeaderChildren?: boolean;
}

interface InlineActivityLayout {
    size: PresenceSize;
    header: { element: HTMLElement; size: PresenceSize; paddingInlineEnd: number; childWidths?: ReadonlyMap<Element, number | null> } | null;
}

const measureHeaderChildWidths = (header: HTMLElement): ReadonlyMap<Element, number | null> => {
    const childWidths = new Map<Element, number | null>();
    for (const child of header.children) {
        if (!(child instanceof HTMLElement)) continue;
        const style = getComputedStyleStrict(child);
        const width = Number.parseFloat(style.width);
        if (style.display === 'none') childWidths.set(child, null);
        else if (Number.isFinite(width)) childWidths.set(child, width);
    }
    return childWidths;
};

const measureInlineActivityLayout = (activity: HTMLElement, options: InlineActivityLayoutOptions = {}): InlineActivityLayout | null => {
    const size = measurePresenceSize(activity);
    if (size === null) return null;
    const header = dom.resolve(':scope > .inline-activity-header', activity);
    const headerBox = header instanceof HTMLElement ? measureLayoutBox(header) : null;
    if (!(header instanceof HTMLElement) || headerBox === null || headerBox.width <= 0 || headerBox.height <= 0) return { size, header: null };
    const headerSize = { width: headerBox.width, height: headerBox.height };
    const paddingInlineEnd = parsePositiveCssPixelValue(getComputedStyleStrict(header).paddingInlineEnd, 0);
    return { size, header: { element: header, size: headerSize, paddingInlineEnd, ...(options.captureHeaderChildren === true ? { childWidths: measureHeaderChildWidths(header) } : {}) } };
};

const stopInlineActivityLayoutMotion = (activity: HTMLElement): void => {
    const header = dom.resolve(':scope > .inline-activity-header', activity);
    if (header instanceof HTMLElement) {
        cancelHeaderMotion(header);
        stopPresenceAnimation(header);
        const { stopButton, closeButton } = resolveHeaderChildren(header, true);
        for (const button of [stopButton, closeButton])
            button
                ?.getAnimations?.()
                .find((candidate) => candidate.id === ACTION_MOTION)
                ?.cancel();
    }
    stopPresenceAnimation(activity);
};

const animateInlineActivityWidth = (activity: HTMLElement, previous: InlineActivityLayout | null, options: { preserveHeaderChildren?: boolean; paddingOnly?: boolean } = {}): Animation | null => {
    stopInlineActivityLayoutMotion(activity);
    const next = measureInlineActivityLayout(activity);
    if (previous === null || next === null) return null;
    const childWidthsFrom = previous.header?.childWidths;
    const paddingOnly = options.paddingOnly === true;
    const headerAnimation = previous.header !== null && next.header !== null && previous.header.element === next.header.element ? animatePresenceMorph(next.header.element, { width: paddingOnly ? next.header.size.width : previous.header.size.width, height: next.header.size.height }, next.header.size, { fadeChildren: false, preserveWrapping: true, paddingInlineEndFrom: previous.header.paddingInlineEnd, ...(paddingOnly || options.preserveHeaderChildren === false ? {} : childWidthsFrom === undefined ? { preserveChildInlineSize: true } : { childWidthsFrom }) }) : null;
    const effect = headerAnimation?.effect;
    if (next.header && effect && effect instanceof KeyframeEffect) {
        const frames = effect.getKeyframes();
        if (frames[0]?.['paddingInlineEnd']) {
            const position = frames.map((frame) => ({
                marginInlineEnd: 'calc(' + String(frame['paddingInlineEnd']) + ' - var(--space-25) - var(--inline-activity-header-actions-space))',
                offset: frame.computedOffset
            }));
            const { stopButton, closeButton } = resolveHeaderChildren(next.header.element, true);
            for (const button of [stopButton, closeButton]) button?.animate(position, { ...effect.getTiming(), id: ACTION_MOTION });
        }
    }
    if (paddingOnly) return headerAnimation;
    const animation = animatePresenceMorph(activity, { width: previous.size.width, height: next.size.height }, next.size, { fadeChildren: false, preserveWrapping: true });
    return animation ?? headerAnimation;
};

const patchInlineActivityLayoutWithMotion = (element: HTMLElement, patch: () => boolean, options: InlineActivityLayoutOptions = {}): boolean => {
    const parent = element.closest('.inline-activity');
    const activity = parent instanceof HTMLElement && parent.getAttribute('data-collapsed') === 'true' && (!isPresenceAnimating(parent) || isPresenceMorphing(parent)) ? parent : null;
    const previous = activity === null ? null : measureInlineActivityLayout(activity, options);
    const changed = patch();
    if (changed && activity !== null && previous !== null) animateInlineActivityWidth(activity, previous);
    return changed;
};

export { animateInlineActivityWidth, measureInlineActivityLayout, patchInlineActivityLayoutWithMotion, stopInlineActivityLayoutMotion };
export type { InlineActivityLayout };
