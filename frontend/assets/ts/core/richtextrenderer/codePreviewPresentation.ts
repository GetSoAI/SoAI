/* SoAI - Shared code and preview surfaces and language badge [frontend/assets/ts/core/richtextrenderer/codePreviewPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { animatePresenceMorph, measurePresenceSize, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';

const CODE_PREVIEW_BADGE_CLASS = 'code-preview-language-badge';
const CODE_PREVIEW_BADGE_LABEL_ATTRIBUTE = 'data-code-preview-language';

const readCode = (pre: HTMLPreElement): HTMLElement | null => {
    const code = pre.firstElementChild;
    return code instanceof HTMLElement && code.tagName === 'CODE' ? code : null;
};

const readCodePreviewBadge = (pre: HTMLPreElement): HTMLElement | null => {
    const badge = dom.resolve(`:scope > .${CODE_PREVIEW_BADGE_CLASS}`, pre);
    return badge instanceof HTMLElement ? badge : null;
};

const removeCodePreviewBadge = (pre: HTMLPreElement): void => {
    const badge = readCodePreviewBadge(pre);
    if (badge === null) return;
    stopPresenceAnimation(badge);
    badge.remove();
};

const updateCodePreviewBadge = (pre: HTMLPreElement, label: string): void => {
    const existing = readCodePreviewBadge(pre);
    const text = existing?.firstElementChild ?? pre.ownerDocument.createElement('span');
    if (text.getAttribute(CODE_PREVIEW_BADGE_LABEL_ATTRIBUTE) !== label) text.setAttribute(CODE_PREVIEW_BADGE_LABEL_ATTRIBUTE, label);
    if (existing !== null) return;
    const badge = pre.ownerDocument.createElement('span');
    badge.className = CODE_PREVIEW_BADGE_CLASS;
    badge.setAttribute('aria-hidden', 'true');
    badge.setAttribute('data-presence-morph', 'true');
    badge.append(text);
    pre.append(badge);
};

const applyCodePreviewPresentation = (pre: HTMLPreElement, state: { surface: HTMLElement | null; ready: boolean; button: HTMLButtonElement; failure: string }): void => {
    const code = readCode(pre);
    const ready = state.surface !== null && state.ready;
    const showPreview = pre.dataset['svgPreviewMode'] !== 'code' && ready;
    pre.toggleAttribute('data-code-preview-ready', ready);
    if (code) code.hidden = showPreview;
    if (state.surface) state.surface.hidden = !showPreview;
    if (showPreview) {
        const language = state.surface instanceof HTMLIFrameElement ? i18n.t('syntaxHighlighter.languages.html') : i18n.t('syntaxHighlighter.languages.svg');
        pre.dataset['previewLanguageLabel'] = i18n.t('richText.svgPreview.languagePreview', { language });
    } else {
        delete pre.dataset['previewLanguageLabel'];
    }
    if (ready) updateCodePreviewBadge(pre, pre.dataset['previewLanguageLabel'] ?? pre.dataset['languageLabel'] ?? '');
    else removeCodePreviewBadge(pre);
    state.button.setAttribute('aria-pressed', String(showPreview));
    const label = showPreview ? i18n.t('richText.svgPreview.showCode') : i18n.t('richText.svgPreview.showPreview');
    state.button.setAttribute('aria-label', label);
    setTooltipText(state.button, state.failure || label);
};

const morphCodePreviewLayout = (pre: HTMLPreElement, badge: HTMLElement | null, render: () => void): void => {
    const elements = badge === null ? [pre] : [pre, badge];
    const sizes = elements.map(measurePresenceSize);
    elements.forEach(stopPresenceAnimation);
    render();
    for (const [index, element] of elements.entries()) {
        const previous = sizes[index];
        const next = measurePresenceSize(element);
        if (previous && next) animatePresenceMorph(element, previous, next, { fadeChildren: false, preserveWrapping: true });
    }
};

const collectCodePreviewFadeElements = (pre: HTMLPreElement, surface: HTMLElement | null): HTMLElement[] => {
    return [readCode(pre), surface, readCodePreviewBadge(pre)?.firstElementChild].filter((element): element is HTMLElement => element instanceof HTMLElement);
};

export { applyCodePreviewPresentation, collectCodePreviewFadeElements, morphCodePreviewLayout, readCode, readCodePreviewBadge, removeCodePreviewBadge };
