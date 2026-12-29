/* SoAI - Chat feature inline activity preview patching [frontend/assets/ts/features/chat/message/messageview/inlineActivityPreviewPatching.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { COLLAPSED_LOADING_SUMMARY_SELECTOR } from '@features/chat/message/messageview/loadingActivityCollapsePolicy.ts';
import { haveEqualChildNodes, syncAttribute, syncClass } from '@core/dom/patching.ts';
import { isCompletedThinkingPreview, STREAMED_PREVIEW_ATTRIBUTE_NAMES } from '@features/chat/message/messageview/inlineActivityText.ts';
import { resolveHeaderChildren, resolveInlineActivityPreviewText } from '@features/chat/message/messageview/inlineActivityHeaderChildrenDomOps.ts';

const STREAMED_PREVIEW_SYNCED_ATTRIBUTE_NAMES = [STREAMED_PREVIEW_ATTRIBUTE_NAMES.root, STREAMED_PREVIEW_ATTRIBUTE_NAMES.status, STREAMED_PREVIEW_ATTRIBUTE_NAMES.latest, STREAMED_PREVIEW_ATTRIBUTE_NAMES.revealAt];

const haveSameClassSet = (left: HTMLElement, right: HTMLElement): boolean => {
    const leftClasses = left.classList;
    const rightClasses = right.classList;
    if (leftClasses.length !== rightClasses.length) {
        return false;
    }
    for (const className of Array.from(leftClasses)) {
        if (!rightClasses.contains(className)) {
            return false;
        }
    }
    return true;
};

const isStreamedPreviewNode = (preview: HTMLElement | null): preview is HTMLElement => {
    return preview?.getAttribute(STREAMED_PREVIEW_ATTRIBUTE_NAMES.root) === 'true';
};

export const retainsStreamedPreviewText = (existing: HTMLElement | null, created: HTMLElement | null): boolean => {
    if (!isStreamedPreviewNode(existing) || !isStreamedPreviewNode(created)) return false;
    const status = created.getAttribute(STREAMED_PREVIEW_ATTRIBUTE_NAMES.status);
    if (status === 'running') return !existing.closest(COLLAPSED_LOADING_SUMMARY_SELECTOR);
    return isCompletedThinkingPreview(created) && Boolean(created.getAttribute(STREAMED_PREVIEW_ATTRIBUTE_NAMES.latest));
};

const patchStreamedPreview = (existingPreview: HTMLElement, createdPreview: HTMLElement): boolean => {
    let changed = false;
    if (syncClass(existingPreview, createdPreview)) {
        changed = true;
    }
    for (const name of STREAMED_PREVIEW_SYNCED_ATTRIBUTE_NAMES) {
        if (syncAttribute({ target: existingPreview, source: createdPreview, name })) {
            changed = true;
        }
    }
    const existingText = resolveInlineActivityPreviewText(existingPreview);
    const createdText = resolveInlineActivityPreviewText(createdPreview);
    if (!existingText || !createdText) {
        return changed;
    }
    if (!createdText.textContent?.trim()) {
        return changed;
    }
    if (syncClass(existingText, createdText)) {
        changed = true;
    }
    if (retainsStreamedPreviewText(existingPreview, createdPreview)) {
        return changed;
    }
    if (syncAttribute({ target: existingPreview, source: createdPreview, name: STREAMED_PREVIEW_ATTRIBUTE_NAMES.visible })) {
        changed = true;
    }
    if (existingText.textContent !== createdText.textContent) {
        existingText.textContent = createdText.textContent;
        changed = true;
    }
    return changed;
};

const patchInlineActivityPreviewNode = (existingHeader: HTMLElement, createdHeader: HTMLElement): boolean => {
    const existingChildren = resolveHeaderChildren(existingHeader);
    const createdChildren = resolveHeaderChildren(createdHeader);
    const existingPreview = existingChildren.preview;
    const createdPreview = createdChildren.preview;
    if (!createdPreview) {
        if (!existingPreview) {
            return false;
        }
        existingPreview.remove();
        return true;
    }
    if (!existingPreview) {
        const cloned = createdPreview.cloneNode(true);
        const anchor = existingChildren.separatorDot ?? existingChildren.name;
        if (anchor) {
            existingHeader.insertBefore(cloned, anchor.nextSibling);
            return true;
        }
        existingHeader.appendChild(cloned);
        return true;
    }
    const existingIsStreamedPreview = isStreamedPreviewNode(existingPreview);
    const createdIsStreamedPreview = isStreamedPreviewNode(createdPreview);
    if (existingIsStreamedPreview && createdIsStreamedPreview) {
        return patchStreamedPreview(existingPreview, createdPreview);
    }
    const existingHidden = existingPreview.hasAttribute('hidden');
    const createdHidden = createdPreview.hasAttribute('hidden');
    if (existingIsStreamedPreview !== createdIsStreamedPreview || !haveSameClassSet(existingPreview, createdPreview) || existingHidden !== createdHidden || !haveEqualChildNodes(existingPreview, createdPreview)) {
        existingPreview.replaceWith(createdPreview.cloneNode(true));
        return true;
    }
    return false;
};

export { patchInlineActivityPreviewNode };
