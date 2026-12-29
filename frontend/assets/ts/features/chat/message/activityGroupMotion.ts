/* SoAI - Inline activity group transitions [frontend/assets/ts/features/chat/message/activityGroupMotion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence } from '@core/animations/presence/public.ts';
import { showInlineActivityHeaderActions } from '@features/chat/message/inlineActivityDetailsMotion.ts';
import { animateInlineActivityWidth, measureInlineActivityLayout } from '@features/chat/message/messageview/inlineActivityLayoutMotion.ts';
import { parseMaxCssDurationMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { resolveHTMLElement, syncAttributeValue } from '@core/dom/patching.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { countUpRunningInlineActivityDuration } from '@features/chat/message/messageview/inlineActivityDurationMotion.ts';
import { ASSISTANT_BODY_KEY_ATTRIBUTE_NAME } from '@features/chat/message/assistantMessageMarkupParts.ts';

export const setActivityGroupExpanded = (group: HTMLElement, expanded: boolean): void => {
    const header = resolveHTMLElement(':scope > .inline-activity-group-summary > .inline-activity-header', group);
    const reveal = resolveHTMLElement(':scope > .inline-activity-group-reveal', group);
    if (!header?.parentElement || !reveal) throw new Error('Missing activity group controls');
    const summary = header.parentElement;
    const toggled = group.getAttribute('data-group-expanded') === String(!expanded);
    const previous = toggled ? measureInlineActivityLayout(summary) : null;
    if (toggled && !expanded) {
        const close = resolveHTMLElement(':scope > .inline-activity-close-button', header);
        if (close) {
            if (close.matches(':focus')) header.focus({ preventScroll: true });
            exitWithPresence(close, null, null);
        }
    }
    syncAttributeValue(group, 'data-group-expanded', String(expanded));
    syncAttributeValue(header, 'aria-expanded', String(expanded));
    reveal.toggleAttribute('inert', !expanded);
    if (toggled) {
        if (expanded) showInlineActivityHeaderActions(summary);
        animateInlineActivityWidth(summary, previous, { paddingOnly: true });
    }
};

const canAnimateGroup = (element: HTMLElement): boolean => element.ownerDocument.visibilityState === 'visible' && typeof element.animate === 'function' && !isReducedAnimationScope(element);

const resolveGroupMotionTiming = (group: HTMLElement): { duration: number; easing: string } => {
    const style = getComputedStyleStrict(group);
    return { duration: parseMaxCssDurationMs(style.getPropertyValue('--duration-activity-group')), easing: style.getPropertyValue('--ease-activity-group').trim() };
};

const foldAbsorbedRows = (group: HTMLElement, rows: readonly HTMLElement[], height: number): void => {
    if (!rows.length || height <= 0 || !canAnimateGroup(group)) return;
    const folding = group.ownerDocument.createElement('div');
    folding.className = 'inline-activity-group-folding';
    folding.setAttribute('aria-hidden', 'true');
    folding.inert = true;
    for (const row of rows) {
        const copy = row.cloneNode(true);
        if (!(copy instanceof HTMLElement)) continue;
        copy.removeAttribute('data-call-id');
        copy.removeAttribute(ASSISTANT_BODY_KEY_ATTRIBUTE_NAME);
        folding.append(copy);
    }
    group.append(folding);
    const animation = folding.animate({ height: [String(height) + 'px', '0px'], opacity: [1, 0] }, { ...resolveGroupMotionTiming(group), fill: 'forwards' });
    animation.addEventListener('finish', () => folding.remove(), { once: true });
    animation.addEventListener('cancel', () => folding.remove(), { once: true });
};

export const reconcileActivityGroupRoot = (existing: HTMLElement, created: HTMLElement, key: string, siblings: Map<string, HTMLElement>): HTMLElement => {
    if (created.classList.contains('inline-activity-group') && existing.classList.contains('inline-activity')) {
        const group = existing.ownerDocument.createElement('div');
        group.className = 'inline-activity-group';
        group.setAttribute(ASSISTANT_BODY_KEY_ATTRIBUTE_NAME, key);
        const members = resolveHTMLElement('.inline-activity-group-reveal', created)?.cloneNode(false);
        if (!(members instanceof HTMLElement)) throw new Error('Missing group reveal');
        const list = existing.ownerDocument.createElement('div');
        list.className = 'inline-activity-group-members';
        members.append(list);
        const incoming = resolveHTMLElement('.inline-activity-group-members', created);
        if (!incoming) throw new Error('Missing incoming group members');
        const absorbed: HTMLElement[] = [];
        for (const child of incoming.children) {
            const memberKey = child.getAttribute(ASSISTANT_BODY_KEY_ATTRIBUTE_NAME);
            if (!memberKey || memberKey === key) continue;
            const member = siblings.get(memberKey);
            if (member?.classList.contains('inline-activity')) {
                absorbed.push(member);
                siblings.delete(memberKey);
            }
        }
        const lastAbsorbed = absorbed.at(-1);
        const absorbedHeight = lastAbsorbed ? measureLayoutBox(lastAbsorbed).bottom - measureLayoutBox(existing).bottom : 0;
        existing.before(group);
        list.append(...absorbed);
        const open = existing.dataset['collapsed'] === 'false' || existing.hasAttribute('data-details-open-pending') || list.matches(':has(> [data-collapsed="false"], > [data-details-open-pending])');
        if (open) {
            const summary = created.firstElementChild?.cloneNode(true);
            if (!(summary instanceof HTMLElement)) throw new Error('Missing group summary');
            group.append(summary, members);
            list.prepend(existing);
            group.setAttribute('data-group-expanded', 'true');
            group.setAttribute('data-forming', '');
        } else {
            existing.removeAttribute(ASSISTANT_BODY_KEY_ATTRIBUTE_NAME);
            group.append(existing, members);
            foldAbsorbedRows(group, absorbed, absorbedHeight);
        }
        return group;
    }
    if (existing.classList.contains('inline-activity-group') && created.classList.contains('inline-activity')) {
        const first = resolveHTMLElement('.inline-activity-group-members > .inline-activity', existing);
        const row = existing.dataset['groupExpanded'] === 'true' ? first : existing.firstElementChild;
        if (!(row instanceof HTMLElement)) throw new Error('Missing first group member');
        if (row !== first) resolveHTMLElement(':scope > .inline-activity-header', row)?.removeAttribute('aria-expanded');
        row.setAttribute(ASSISTANT_BODY_KEY_ATTRIBUTE_NAME, key);
        const remaining = first?.parentElement;
        let previous = existing;
        if (remaining) {
            for (const member of Array.from(remaining.children)) {
                const memberKey = member.getAttribute(ASSISTANT_BODY_KEY_ATTRIBUTE_NAME);
                if (member instanceof HTMLElement && memberKey && memberKey !== key && !siblings.has(memberKey)) {
                    siblings.set(memberKey, member);
                    previous.after(member);
                    previous = member;
                }
            }
        }
        existing.replaceWith(row);
        return row;
    }
    return existing;
};

type GroupOutcome = 'success' | 'failure';
type BadgePulse = { outcome: GroupOutcome; iterations: number };

const pendingPulses = new WeakMap<HTMLElement, BadgePulse[]>();

const groupOutcome = (member: Element): GroupOutcome | null => {
    if (member.classList.contains('inline-activity-status-error')) return 'failure';
    return member.classList.contains('inline-activity-status-completed') ? 'success' : null;
};

export const collectGroupOutcomes = (incoming: Element, members?: HTMLElement, summary?: HTMLElement): GroupOutcome[] => {
    const previous = new Map<string, GroupOutcome>();
    const remember = (member: Element): void => {
        const callId = member.getAttribute('data-call-id');
        const outcome = groupOutcome(member);
        if (callId && outcome) previous.set(callId, outcome);
    };
    if (summary) remember(summary);
    if (members) for (const member of members.children) remember(member);
    const outcomes: GroupOutcome[] = [];
    for (const member of incoming.children) {
        const callId = member.getAttribute('data-call-id');
        const outcome = groupOutcome(member);
        if (!callId || !outcome || previous.get(callId) === outcome) continue;
        outcomes.push(outcome);
        previous.set(callId, outcome);
    }
    return outcomes;
};

export const pulseActivityGroupBadge = (summary: HTMLElement, outcomes: GroupOutcome[]): void => {
    if (!outcomes.length) return;
    const badge = resolveHTMLElement('.inline-activity-group-count', summary);
    if (!badge) return;
    if (!canAnimateGroup(badge)) {
        pendingPulses.get(badge)?.splice(0);
        return;
    }
    const pending = pendingPulses.get(badge);
    const queue = pending ?? [];
    for (const outcome of outcomes) {
        const last = queue.at(-1);
        if (last?.outcome === outcome) last.iterations += 1;
        else queue.push({ outcome, iterations: 1 });
    }
    if (pending) return;
    pendingPulses.set(badge, queue);
    const playNext = (): void => {
        const pulse = queue.shift();
        if (!pulse || !badge.isConnected || !canAnimateGroup(badge)) {
            pendingPulses.delete(badge);
            return;
        }
        const style = getComputedStyleStrict(badge);
        const backgroundColor = style.backgroundColor;
        const color = pulse.outcome === 'success' ? 'var(--status-green)' : 'var(--status-red)';
        const tint = 'color-mix(in srgb, ' + color + ' 32%, ' + backgroundColor + ')';
        const easing = style.getPropertyValue('--ease-in-out').trim();
        const animation = badge.animate([{ backgroundColor, easing }, { backgroundColor: tint, easing }, { backgroundColor }], {
            id: 'group-' + pulse.outcome,
            iterations: pulse.iterations,
            duration: parseMaxCssDurationMs(style.getPropertyValue('--duration-800'))
        });
        animation.addEventListener('finish', playNext, { once: true });
        animation.addEventListener('cancel', () => pendingPulses.delete(badge), { once: true });
    };
    playNext();
};

const revealActivityGroup = (group: HTMLElement, previousHeight: number): void => {
    group.removeAttribute('data-forming');
    if (!canAnimateGroup(group)) return;
    const summary = group.firstElementChild;
    const list = resolveHTMLElement('.inline-activity-group-members', group);
    if (!(summary instanceof HTMLElement) || !list) return;
    const timing = resolveGroupMotionTiming(group);
    const offset = measureLayoutBox(list).top - measureLayoutBox(summary).top;
    const margin = Number.parseFloat(getComputedStyleStrict(summary).marginBlockEnd);
    const height = String(list.offsetHeight) + 'px';
    const indent = getComputedStyleStrict(list).paddingInlineStart;
    const mask = { maskImage: 'linear-gradient(transparent, black 24%)', maskSize: '100% 200%', maskRepeat: 'no-repeat' };
    summary.animate(
        [
            { ...mask, opacity: 0, translate: '0 -100%', maskPosition: '0 -100%', marginBlockEnd: String(margin - offset) + 'px' },
            { ...mask, opacity: 1, translate: '0 0', maskPosition: '0 50%', marginBlockEnd: String(margin) + 'px' }
        ],
        timing
    );
    list.animate({ paddingInlineStart: ['0px', indent], height: [String(previousHeight) + 'px', height] }, timing);
};

export const resolveGroupPromotionDurationMs = (summary: HTMLElement, incoming: HTMLElement): number | null => {
    const settledDuration = incoming.firstElementChild?.getAttribute('data-settled-duration-ms');
    if (!settledDuration || resolveHTMLElement('.inline-activity-group-count', summary)) return null;
    return Number(settledDuration);
};

export const presentActivityGroupPatch = (group: HTMLElement, summary: HTMLElement, patch: { formingHeight: number | null; promotionDurationMs: number | null; outcomes: GroupOutcome[] }): void => {
    setActivityGroupExpanded(group, group.dataset['groupExpanded'] === 'true');
    if (patch.formingHeight !== null) revealActivityGroup(group, patch.formingHeight);
    if (patch.promotionDurationMs !== null && summary.classList.contains('inline-activity-status-running')) countUpRunningInlineActivityDuration(summary, patch.promotionDurationMs);
    pulseActivityGroupBadge(summary, patch.outcomes);
};

export const canAnimateGroupRows = (group: HTMLElement): boolean => group.dataset['groupExpanded'] === 'true' && !group.hasAttribute('data-forming') && canAnimateGroup(group);
