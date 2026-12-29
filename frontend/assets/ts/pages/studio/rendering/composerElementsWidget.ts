/* SoAI - Studio element construction and size morphs [frontend/assets/ts/pages/studio/rendering/composerElementsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence, animatePresenceMorph, isPresenceExiting, isPresenceMorphing, measurePresenceSize, setPresenceHidden, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { applyImmediateTextContent } from '@core/dom/textContent.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { setSegmentedBadge } from '@core/ui/controls/segmentedcontrol/view.ts';

import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { customOutputAvailability, outputResolutionText, outputSize, renderOutputValue, sizeHelp } from '@pages/studio/rendering/composerSizeFieldsWidget.ts';

type StudioMorphEntry = readonly [HTMLElement, () => void];

const morphStudioElements = (entries: readonly StudioMorphEntry[], animate = true): void => {
    const before = entries.map(([element]) => (animate && element.isConnected && !isReducedAnimationScope(element) ? measurePresenceSize(element) : null));
    entries.forEach(([element]) => {
        if (isPresenceMorphing(element)) stopPresenceAnimation(element);
    });
    entries.forEach(([, mutate]) => mutate());
    const after = entries.map(([element], index) => (before[index] != null ? measurePresenceSize(element) : null));
    entries.forEach(([element], index) => {
        const from = before[index];
        const to = after[index];
        if (from != null && to != null) animatePresenceMorph(element, from, to, { preserveWrapping: true, fadeChildren: false });
    });
};

const syncStudioCountBadge = (badge: HTMLElement, count: number, animate: boolean): void => setSegmentedBadge(badge, count > 0 ? i18n.formatNumber(count) : null, animate);

const expandStudioDisclosure = (host: HTMLElement | null, markup: TrustedHtml, patchRetained?: (current: HTMLElement, incoming: HTMLElement) => void): HTMLElement | null => {
    if (host === null) return null;
    const existing = host.firstElementChild;
    const node = existing instanceof HTMLElement ? existing : requireSingleRootElement({ documentRef: host.ownerDocument, html: markup });
    if (node === existing) patchRetained?.(node, requireSingleRootElement({ documentRef: host.ownerDocument, html: markup }));
    insertWithPresence(host, node);
    return node;
};

const collapseStudioDisclosure = (host: HTMLElement | null): void => {
    const existing = host?.firstElementChild;
    if (existing instanceof HTMLElement && !isPresenceExiting(existing)) removeWithPresence(existing);
};

const updateStudioDisclosureText = (element: HTMLElement | null, text: string, animate = true): void => {
    if (element === null) return;
    replaceContentWithFade(element, text, (value) => applyImmediateTextContent(element, value), element.textContent, animate);
};

const syncStudioHint = (element: HTMLElement | null, text: string): void => {
    if (element === null) return;
    const hidden = text === '';
    if (!hidden) updateStudioDisclosureText(element, text, !element.hidden);
    setPresenceHidden(element, hidden, {
        wrap: (change) => {
            change();
            if (element.hidden) updateStudioDisclosureText(element, '', false);
        }
    });
};

const animateStudioOutputValue = (value: HTMLElement, next: HTMLElement, animate = true): void => {
    replaceContentWithFade(value, next.innerHTML, () => value.replaceChildren(...next.childNodes), value.innerHTML, animate);
};

const showStudioInlineWarning = (surface: HTMLElement, message: string): void => {
    if (message === '') return;
    syncTextContent(surface, message);
    setPresenceHidden(surface, false);
};

const syncStudioOutputPresentation = (fields: HTMLElement, state: StudioSessionState): void => {
    const text = outputResolutionText(state);
    const value = studioRef(fields, 'output-value');
    if (value !== null) {
        const next = requireSingleRootElement({ documentRef: fields.ownerDocument, html: renderOutputValue(outputSize(state), text) });
        animateStudioOutputValue(value, next);
    }
    syncStudioHint(studioRef(fields, 'output-limit'), text.caption);
    if (state.mode !== 'upscale') syncStudioHint(studioRef(fields, 'size-help'), sizeHelp(state));
    const custom = optionalStudioChild(fields, '#studio-output-editor [data-choice-value="custom"]', HTMLButtonElement);
    if (custom !== null) {
        const { disabled, tooltip } = customOutputAvailability(state);
        custom.disabled = disabled;
        syncAttributeValue(custom, 'aria-disabled', String(disabled));
        setTooltipText(custom, tooltip ?? custom.getAttribute('aria-label'));
    }
};

export { animateStudioOutputValue, syncStudioOutputPresentation, syncStudioCountBadge, morphStudioElements, expandStudioDisclosure, collapseStudioDisclosure, updateStudioDisclosureText, showStudioInlineWarning, syncStudioHint };
export type { StudioMorphEntry };
