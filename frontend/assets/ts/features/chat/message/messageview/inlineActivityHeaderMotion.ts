/* SoAI - Coordinate collapsed activity layout and content changes [frontend/assets/ts/features/chat/message/messageview/inlineActivityHeaderMotion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { retainsStreamedPreviewText } from '@features/chat/message/messageview/inlineActivityPreviewPatching.ts';
import { parseMaxCssDurationMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { resolveHeaderChildren, resolveInlineActivityPreviewText } from '@features/chat/message/messageview/inlineActivityHeaderChildrenDomOps.ts';
import { STREAMED_PREVIEW_ATTRIBUTE_NAMES } from '@features/chat/message/messageview/inlineActivityText.ts';
import { isRtl } from '@core/layout/direction.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { INLINE_ACTIVITY_DURATION_RESERVE_PROPERTY } from '@features/chat/message/messageview/inlineActivityDuration.ts';
import { dom } from '@core/dom/dom.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import { syncRunningInlineActivityDuration } from '@features/chat/message/messageview/inlineActivityDurationDomSync.ts';

type SlotName = 'icon' | 'name' | 'preview' | 'count';

interface SwapFrames {
    exit: Keyframe[];
    enter: Keyframe[];
}

const TEXT_HANDOFF = 0.45;

const resolveThinkingFrames = (text: HTMLElement, replacing: boolean): Keyframe[] => {
    const rtl = isRtl(text);
    const feather = 12;
    const span = String(Math.ceil(measureLayoutBox(text).width) + feather) + 'px';
    const mask = {
        maskImage: 'linear-gradient(to ' + (rtl ? 'left' : 'right') + ', black calc(100% - ' + String(feather) + 'px), transparent)',
        maskSize: span + ' 100%',
        maskRepeat: 'no-repeat'
    };
    const start = { ...mask, maskPosition: rtl ? 'calc(100% + ' + span + ') 0' : '-' + span + ' 0' };
    return [start, { ...start, offset: replacing ? TEXT_HANDOFF : 0 }, { ...mask, maskPosition: rtl ? '100% 0' : '0px 0' }];
};

const resolveSwapFrames = (slot: SlotName, fromOpacity: number): SwapFrames => {
    if (slot === 'count')
        return {
            exit: [
                { opacity: fromOpacity, translate: '0 0' },
                { opacity: 0, offset: 0.3 },
                { opacity: 0, translate: '0 -3px' }
            ],
            enter: [
                { opacity: 0, translate: '0 3px' },
                { opacity: 0, offset: 0.7 },
                { opacity: 1, translate: '0 0' }
            ]
        };
    return {
        exit: [{ opacity: fromOpacity }, { opacity: 0, offset: TEXT_HANDOFF }, { opacity: 0 }],
        enter: [{ opacity: 0 }, { opacity: 0, offset: fromOpacity ? TEXT_HANDOFF : 0 }, { opacity: 1 }]
    };
};

interface SlotBox {
    inlineStart: number;
    top: number;
    width: number;
    height: number;
    contentWidth: number;
}

interface SlotCapture {
    signature: string;
    box: SlotBox | null;
    opacity: number;
    clone: HTMLElement | null;
}

interface HeaderCapture {
    width: number;
    slots: Record<SlotName, SlotCapture>;
}

interface ActiveTransaction {
    animations: Animation[];
    ghosts: HTMLElement[];
}

const SLOT_NAMES: readonly SlotName[] = ['icon', 'name', 'preview', 'count'];
export const MORPH_ATTRIBUTE = 'data-header-morphing';
export const HEADER_MOTION_ATTRIBUTES: ReadonlySet<string> = new Set([MORPH_ATTRIBUTE]);
const GHOST_CLASS = 'inline-activity-swap-ghost';
const WIDTH_THRESHOLD_PX = 0.5;

const activeTransactions = new WeakMap<HTMLElement, ActiveTransaction>();
const deferredPatches = new WeakMap<HTMLElement, () => void>();

const readSlotSignature = (slot: SlotName, element: HTMLElement | null): string => {
    if (element === null) return '';
    if (slot === 'icon') return element.innerHTML;
    if (slot === 'count' || slot === 'name') return element.textContent ?? '';
    if (element.hasAttribute('hidden')) return '';
    return resolveInlineActivityPreviewText(element)?.textContent ?? '';
};

const motionTargetForSlot = (slot: SlotName, element: HTMLElement): HTMLElement => (slot === 'preview' && !element.closest('.inline-activity-group-summary') ? (resolveInlineActivityPreviewText(element) ?? element) : element);

const headerPatchNeedsMotion = (existingHeader: HTMLElement, createdHeader: HTMLElement): boolean => {
    const existing = resolveHeaderChildren(existingHeader);
    const created = resolveHeaderChildren(createdHeader);
    if (existing.count?.textContent?.length !== created.count?.textContent?.length) return true;
    if (readSlotSignature('icon', existing.icon) !== readSlotSignature('icon', created.icon)) return true;
    if (readSlotSignature('name', existing.name) !== readSlotSignature('name', created.name)) return true;
    if (!retainsStreamedPreviewText(existing.preview, created.preview) && readSlotSignature('preview', existing.preview) !== readSlotSignature('preview', created.preview)) return true;
    if (existing.duration?.style.getPropertyValue(INLINE_ACTIVITY_DURATION_RESERVE_PROPERTY) !== created.duration?.style.getPropertyValue(INLINE_ACTIVITY_DURATION_RESERVE_PROPERTY)) return true;
    if ((existing.separatorDot === null) !== (created.separatorDot === null)) return true;
    return existing.leadingIcon?.getAttribute('data-leading-variant') !== created.leadingIcon?.getAttribute('data-leading-variant');
};

const captureHeader = (header: HTMLElement, activity: HTMLElement, comparison: HTMLElement | null): HeaderCapture => {
    const headerRect = measureLayoutBox(header);
    const rightToLeft = isRtl(header);
    const elements = resolveHeaderChildren(header);
    const incoming = comparison && resolveHeaderChildren(comparison);
    const interrupted = activeTransactions.get(header);
    const captureSlot = (slot: SlotName): SlotCapture => {
        const element = elements[slot];
        const signature = readSlotSignature(slot, element);
        if (element === null || signature === '') return { signature, box: null, opacity: 1, clone: null };
        const rect = measureLayoutBox(element);
        const inlineStart = rightToLeft ? headerRect.right - rect.right : rect.left - headerRect.left;
        const motionTarget = motionTargetForSlot(slot, element);
        const contentWidth = slot === 'preview' ? measureLayoutBox(resolveInlineActivityPreviewText(element) ?? element).width + Number.parseFloat(getComputedStyleStrict(element).textIndent) : 0;
        const changing = incoming ? signature !== readSlotSignature(slot, incoming[slot]) : slot === 'preview';
        const opacity = interrupted ? Number.parseFloat(getComputedStyleStrict(motionTarget).opacity) : 1;
        const outgoing = changing && slot === 'preview' && opacity < 0.5 && activity.classList.contains('inline-activity-group-summary') ? interrupted?.ghosts.find((ghost) => ghost.firstElementChild?.classList.contains('inline-activity-preview'))?.firstElementChild : null;
        const clone = changing && !(slot === 'count' && incoming?.count) ? (outgoing ?? element).cloneNode(true) : null;
        if (clone && !(clone instanceof HTMLElement)) throw new Error('Cannot capture activity header content.');
        return {
            signature,
            box: { inlineStart, top: rect.top - headerRect.top, width: rect.width, height: rect.height, contentWidth },
            opacity,
            clone
        };
    };
    return {
        width: Number.parseFloat(getComputedStyleStrict(activity).width),
        slots: { icon: captureSlot('icon'), name: captureSlot('name'), preview: captureSlot('preview'), count: captureSlot('count') }
    };
};

const clearHeaderMotion = (header: HTMLElement): void => {
    const active = activeTransactions.get(header);
    if (active === undefined) return;
    activeTransactions.delete(header);
    active.animations.forEach((animation) => animation.cancel());
    active.ghosts.forEach((ghost) => ghost.remove());
    header.closest('.inline-activity')?.removeAttribute(MORPH_ATTRIBUTE);
};

const applyDeferredPatch = (header: HTMLElement): void => {
    const patch = deferredPatches.get(header);
    deferredPatches.delete(header);
    if (header.isConnected) patch?.();
};

export const cancelHeaderMotion = (header: HTMLElement): void => {
    clearHeaderMotion(header);
    if (deferredPatches.has(header)) queueMicrotask(() => applyDeferredPatch(header));
};

const createGhost = (header: HTMLElement, capture: SlotCapture): HTMLElement | null => {
    const clone = capture.clone;
    if (!capture.box || !clone) return null;
    const ghost = header.ownerDocument.createElement('span');
    ghost.className = GHOST_CLASS;
    ghost.setAttribute('aria-hidden', 'true');
    ghost.style.setProperty('inset-inline-start', `${String(capture.box.inlineStart)}px`);
    if (clone.classList.contains('inline-activity-preview')) {
        clone.removeAttribute(STREAMED_PREVIEW_ATTRIBUTE_NAMES.root);
        const timer = resolveHeaderChildren(header).duration;
        const style = getComputedStyleStrict(header);
        const reserve = Number.parseFloat(style.paddingInlineEnd) + (timer ? timer.offsetWidth + Number.parseFloat(style.columnGap) : 0);
        ghost.style.setProperty('max-inline-size', 'max(0px, calc(100% - ' + String(capture.box.inlineStart + reserve) + 'px))');
    }
    ghost.style.setProperty('inset-block-start', `${String(capture.box.top)}px`);
    ghost.style.setProperty('width', `${String(capture.box.width)}px`);
    ghost.style.setProperty('height', `${String(capture.box.height)}px`);
    clone.removeAttribute('id');
    ghost.append(clone);
    header.append(ghost);
    return ghost;
};

const isHeaderTextTruncated = (header: HTMLElement): boolean => {
    for (const text of Array.from(dom.resolveAll('.inline-activity-name, .inline-activity-preview-text, .inline-activity-file-preview-leading', header))) {
        if (text.scrollWidth > text.clientWidth + 1 && text.closest(`.${GHOST_CLASS}`) === null) return true;
    }
    return false;
};

export const ownsToolPreviewEntrance = (activity: HTMLElement): boolean => activity.matches('.inline-activity-type-tool.inline-activity-status-running:not([data-tool-leaf="subagent_spawn"])');

const playSlot = (inputArguments: { header: HTMLElement; slot: SlotName; element: HTMLElement | null; before: SlotCapture; timing: KeyframeAnimationOptions; active: ActiveTransaction }): void => {
    const { header, slot, element, before, timing, active } = inputArguments;
    const target = element && motionTargetForSlot(slot, element);
    const reveal = slot === 'preview' && target && header.parentElement?.classList.contains('inline-activity-type-thinking');
    const crossfade = slot === 'preview' && target && before.clone && header.parentElement?.classList.contains('inline-activity-group-summary');
    const frames = crossfade ? { exit: [{ opacity: 1 }, { opacity: 0 }], enter: [{ opacity: 0 }, { opacity: 1 }] } : resolveSwapFrames(slot, before.clone ? before.opacity : 0);
    const ghost = createGhost(header, before);
    if (ghost !== null) {
        active.ghosts.push(ghost);
        active.animations.push(ghost.animate(frames.exit, { ...timing, fill: 'both' }));
    }
    if (target !== null) {
        const enter = reveal ? resolveThinkingFrames(target, ghost !== null) : frames.enter;
        active.animations.push(target.animate(enter, timing));
    }
};

const animateHeaderChanges = (inputArguments: { header: HTMLElement; activity: HTMLElement; before: HeaderCapture }): void => {
    const { header, activity, before } = inputArguments;

    const style = getComputedStyleStrict(activity);
    const active: ActiveTransaction = { animations: [], ghosts: [] };
    const timing: KeyframeAnimationOptions = { duration: parseMaxCssDurationMs(style.getPropertyValue('--duration-activity-morph')), easing: style.getPropertyValue('--ease-activity-morph').trim(), fill: 'backwards' };
    const width = Number.parseFloat(style.width);
    const elements = resolveHeaderChildren(header);
    const { preview, count: badge, separatorDot } = elements;
    const text = preview && resolveInlineActivityPreviewText(preview);
    const oldBadge = before.slots.count.box;
    const previous = before.slots.preview.box;
    const appended = badge && preview && text && previous && (text.textContent === before.slots.preview.signature || (text.textContent ?? '').startsWith(before.slots.preview.signature + ', '));
    const distance = appended ? measureLayoutBox(text).width - previous.contentWidth : 0;
    const clipped = preview && preview.scrollWidth > preview.clientWidth + 1;
    const resizing = Number.isFinite(before.width) && Number.isFinite(width) && Math.abs(before.width - width) > WIDTH_THRESHOLD_PX;
    const truncated = resizing && (clipped || (!appended && isHeaderTextTruncated(header)));
    if (badge && !oldBadge) {
        const space = measureLayoutBox(badge).width + Number.parseFloat(getComputedStyleStrict(header).columnGap);
        active.animations.push(badge.animate({ marginInlineEnd: [String(-space) + 'px', '0px'] }, timing));
    }
    const name = elements.name;
    const previousName = before.slots.name.box;
    if (badge && oldBadge && name && previousName) {
        const nextWidth = measureLayoutBox(name).width;
        if (Math.abs(previousName.width - nextWidth) > WIDTH_THRESHOLD_PX) {
            active.animations.push(name.animate({ width: [String(previousName.width) + 'px', String(nextWidth) + 'px'] }, timing));
        }
    }
    if (oldBadge && !badge && separatorDot) {
        const space = String(oldBadge.width + Number.parseFloat(getComputedStyleStrict(header).columnGap)) + 'px';
        active.animations.push(separatorDot.animate([{ marginInlineStart: space }, { marginInlineStart: space, offset: 0.3 }, { marginInlineStart: '0px' }], timing));
    }
    let previewAppeared = false;
    for (const slot of SLOT_NAMES) {
        const next = readSlotSignature(slot, elements[slot]);
        if (slot === 'preview' && appended) {
            if (clipped && distance > WIDTH_THRESHOLD_PX) active.animations.push(preview.animate({ textIndent: [String(-Math.ceil(distance)) + 'px', '0px'] }, timing));
            continue;
        }
        if (next === before.slots[slot].signature) continue;
        if (slot === 'count' && oldBadge && badge) continue;

        if (slot === 'preview' && before.slots.preview.signature === '') {
            previewAppeared = true;
            if (ownsToolPreviewEntrance(activity)) continue;
        }
        playSlot({ header, slot, element: next ? elements[slot] : null, before: before.slots[slot], timing, active });
    }
    if (previewAppeared && separatorDot !== null) {
        const space = separatorDot.offsetWidth + Number.parseFloat(getComputedStyleStrict(header).columnGap);
        const offset = Math.min(1, space / Math.max(space, width - before.width));
        active.animations.push(
            separatorDot.animate(
                [
                    { opacity: 0, marginInlineEnd: String(-space) + 'px' },
                    { opacity: 0, marginInlineEnd: '0px', offset },
                    { opacity: 1, marginInlineEnd: '0px' }
                ],
                timing
            )
        );
    }
    if (resizing && activity.getAttribute('data-collapsed') === 'true') {
        activity.setAttribute(MORPH_ATTRIBUTE, truncated ? 'elided' : 'reveal');
        active.animations.push(activity.animate([{ width: `${String(before.width)}px` }, { width: `${String(width)}px` }], timing));
    }
    if (active.animations.length === 0) return;
    activeTransactions.set(header, active);
    const settle = (): void => {
        if (activeTransactions.get(header) !== active || active.animations.some((animation) => animation.playState === 'running')) return;
        clearHeaderMotion(header);
        applyDeferredPatch(header);
    };
    for (const animation of active.animations) {
        animation.addEventListener('finish', settle, { once: true });
        animation.addEventListener('cancel', settle, { once: true });
    }
};

export const canRevealHeader = (header: HTMLElement): boolean => header.parentElement?.getAttribute('data-collapsed') === 'true' && header.isConnected && header.ownerDocument.visibilityState === 'visible' && typeof header.animate === 'function' && !header.closest('[inert]') && !isReducedAnimationScope(header) && header.getClientRects().length > 0;

export const patchCollapsedHeader = (header: HTMLElement, comparison: HTMLElement | null, commit: () => boolean): boolean => {
    const activity = header.parentElement;
    const active = activeTransactions.get(header);
    if (active && comparison && activity?.matches('.inline-activity-group-summary.inline-activity-status-running') && canRevealHeader(header)) {
        deferredPatches.set(header, () => {
            patchCollapsedHeader(header, comparison, () => {
                const changed = commit();
                if (resolveHeaderChildren(header).duration) syncRunningInlineActivityDuration(activity, serverEpochMs());
                return changed;
            });
        });
        return true;
    }
    deferredPatches.delete(header);
    if (comparison && !headerPatchNeedsMotion(header, comparison)) return commit();
    if (!activity || !canRevealHeader(header)) {
        clearHeaderMotion(header);
        return commit();
    }
    const before = captureHeader(header, activity, comparison);
    clearHeaderMotion(header);
    const changed = commit();
    if (changed) animateHeaderChanges({ header, activity, before });
    return changed;
};
