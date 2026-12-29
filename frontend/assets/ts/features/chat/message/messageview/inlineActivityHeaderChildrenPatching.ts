/* SoAI - Chat feature inline activity header children patching [frontend/assets/ts/features/chat/message/messageview/inlineActivityHeaderChildrenPatching.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, isPresenceExiting, preparePresenceEnter, removeWithPresence } from '@core/animations/presence/public.ts';
import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { haveEqualChildNodes, syncAttribute, syncAttributes, syncClass, syncTextContent } from '@core/dom/patching.ts';
import { reapplyInlineActivityDetailsPendingChrome } from '@features/chat/message/inlineActivityDetailsPendingState.ts';
import { patchInlineActivityPreviewNode } from '@features/chat/message/messageview/inlineActivityPreviewPatching.ts';
import { INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE } from '@features/chat/message/messageview/inlineActivityDuration.ts';
import { ownsToolPreviewEntrance, patchCollapsedHeader } from '@features/chat/message/messageview/inlineActivityHeaderMotion.ts';
import { patchInlineActivityLayoutWithMotion } from '@features/chat/message/messageview/inlineActivityLayoutMotion.ts';
import { insertBeforeHeaderActions, moveBeforeAnchorIfAfter, removeUnownedHeaderDurationNodes, resolveHeaderChildren, resolveInlineActivityPreviewText } from '@features/chat/message/messageview/inlineActivityHeaderChildrenDomOps.ts';

const INLINE_ACTIVITY_STOP_REQUESTED_ATTRIBUTE = 'data-inline-activity-stop-requested';

const syncHeaderChildNode = (inputArguments: { existingHeader: HTMLElement; existingNode: HTMLElement | null; createdNode: HTMLElement | null; anchor: HTMLElement | null; presence?: boolean }): boolean => {
    const existingNode = inputArguments.existingNode;
    const createdNode = inputArguments.createdNode;
    if (!createdNode) {
        if (!existingNode || isPresenceExiting(existingNode)) {
            return false;
        }
        if (inputArguments.presence === true) {
            removeWithPresence(existingNode);
        } else {
            existingNode.remove();
        }
        return true;
    }
    if (!existingNode) {
        const cloned = createdNode.cloneNode(true);
        if (!(cloned instanceof HTMLElement)) {
            throw new Error('Inline activity header patch failed to clone a header child.');
        }
        if (inputArguments.presence === true) {
            insertWithPresence(inputArguments.existingHeader, cloned, inputArguments.anchor);
        } else {
            inputArguments.existingHeader.insertBefore(cloned, inputArguments.anchor);
        }
        return true;
    }
    let changed = false;
    if (inputArguments.presence === true && isPresenceExiting(existingNode)) {
        insertWithPresence(inputArguments.existingHeader, existingNode, inputArguments.anchor);
        changed = true;
    }
    if (syncClass(existingNode, createdNode)) {
        changed = true;
    }
    if (syncAttributes({ target: existingNode, source: createdNode })) {
        changed = true;
    }
    if (!haveEqualChildNodes(existingNode, createdNode)) {
        existingNode.textContent = '';
        for (const node of Array.from(createdNode.childNodes)) {
            existingNode.appendChild(node.cloneNode(true));
        }
        changed = true;
    }
    return changed;
};

const patchDurationNode = (existingHeader: HTMLElement, createdHeader: HTMLElement): boolean => {
    const existingDuration = resolveHeaderChildren(existingHeader).duration;
    const createdDuration = resolveHeaderChildren(createdHeader).duration;
    let changed = removeUnownedHeaderDurationNodes(existingHeader, existingDuration);
    if (!createdDuration) {
        if (!existingDuration) {
            return changed;
        }
        existingDuration.remove();
        return true;
    }
    if (!existingDuration) {
        insertBeforeHeaderActions(existingHeader, createdDuration.cloneNode(true));
        return true;
    }
    const nextLabel = createdDuration.textContent ?? '';
    const syncPresentation = (): boolean => {
        const classChanged = syncClass(existingDuration, createdDuration);
        return syncAttributes({ target: existingDuration, source: createdDuration }) || classChanged;
    };
    const activity = existingHeader.closest('.inline-activity');
    const settled = activity?.classList.contains('inline-activity-status-running') === false;
    if (!settled && existingDuration.hasAttribute(INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE)) return changed;
    if (settled && activity.getAttribute('data-collapsed') !== 'true' && activity.classList.contains('inline-activity-type-loading')) {
        return (
            replaceContentWithFade(
                existingDuration,
                createdDuration.outerHTML,
                () => {
                    patchInlineActivityLayoutWithMotion(existingHeader, () => {
                        const labelChanged = syncTextContent(existingDuration, nextLabel);
                        return syncPresentation() || labelChanged;
                    });
                },
                existingDuration.outerHTML
            ) || changed
        );
    }
    if (syncPresentation()) changed = true;
    return (
        replaceContentWithFade(
            existingDuration,
            nextLabel,
            (label) => {
                syncTextContent(existingDuration, label);
            },
            existingDuration.textContent,
            settled && existingHeader.ownerDocument.visibilityState === 'visible'
        ) || changed
    );
};

const applyInlineActivityHeaderChildrenPatch = (existingHeader: HTMLElement, createdHeader: HTMLElement): boolean => {
    const activity = existingHeader.closest('.inline-activity');
    const collapsed = activity instanceof HTMLElement && activity.getAttribute('data-collapsed') === 'true';
    let changed = false;
    if (syncClass(existingHeader, createdHeader)) {
        changed = true;
    }
    if (syncAttribute({ target: existingHeader, source: createdHeader, name: 'data-action' })) {
        changed = true;
    }
    const callChanged = syncAttribute({ target: existingHeader, source: createdHeader, name: 'data-call-id' });
    if (callChanged) changed = true;
    for (const name of ['role', 'tabindex', 'data-presence-morph', 'aria-disabled', 'data-toggle-disabled', 'data-tooltip', 'aria-label']) {
        if (syncAttribute({ target: existingHeader, source: createdHeader, name })) changed = true;
    }
    const existingChildren = resolveHeaderChildren(existingHeader, activity?.classList.contains('inline-activity-group-summary'));
    const createdChildren = resolveHeaderChildren(createdHeader);
    const name = existingChildren.name;
    if (syncHeaderChildNode({ existingHeader, existingNode: existingChildren.leadingIcon, createdNode: createdChildren.leadingIcon, anchor: existingChildren.statusLed ?? existingChildren.icon ?? name })) {
        changed = true;
    }
    const existingStatusLed = existingChildren.statusLed;
    const createdStatusLed = createdChildren.statusLed;
    if (createdStatusLed && existingStatusLed) {
        if (syncClass(existingStatusLed, createdStatusLed)) {
            changed = true;
        }
        if (syncAttributes({ target: existingStatusLed, source: createdStatusLed })) {
            changed = true;
        }
    } else if (createdStatusLed) {
        const existingIcon = resolveHeaderChildren(existingHeader).icon;
        const anchor = existingIcon ?? name;
        const cloned = createdStatusLed.cloneNode(true);
        if (anchor) {
            existingHeader.insertBefore(cloned, anchor);
        } else {
            existingHeader.appendChild(cloned);
        }
        changed = true;
    } else if (existingStatusLed) {
        existingStatusLed.remove();
        changed = true;
    }
    if (syncHeaderChildNode({ existingHeader, existingNode: existingChildren.icon, createdNode: createdChildren.icon, anchor: name })) {
        changed = true;
    }
    const existingName = existingChildren.name;
    const createdName = createdChildren.name;
    if (createdName && existingName) {
        if (syncClass(existingName, createdName)) {
            changed = true;
        }
        if (syncAttributes({ target: existingName, source: createdName })) {
            changed = true;
        }
        changed = collapsed
            ? syncTextContent(existingName, createdName.textContent ?? '') || changed
            : replaceContentWithFade(existingName, createdName.textContent ?? '', (value) => {
                  patchInlineActivityLayoutWithMotion(existingHeader, () => syncTextContent(existingName, value));
              }) || changed;
    } else if (createdName) {
        const currentChildren = resolveHeaderChildren(existingHeader);
        const separatorDot = currentChildren.separatorDot;
        const preview = currentChildren.preview;
        const duration = currentChildren.duration;
        const anchor = separatorDot ?? preview ?? duration ?? null;
        const cloned = createdName.cloneNode(true);
        if (anchor) {
            existingHeader.insertBefore(cloned, anchor);
        } else {
            existingHeader.appendChild(cloned);
        }
        changed = true;
    } else if (existingName) {
        existingName.remove();
        changed = true;
    }
    const currentCount = existingChildren.count;
    const nextCount = createdChildren.count;
    if (currentCount && nextCount) changed = syncTextContent(currentCount, nextCount.textContent ?? '') || changed;
    else if (currentCount) {
        currentCount.remove();
        changed = true;
    } else if (nextCount && name) {
        name.after(nextCount.cloneNode(true));
        changed = true;
    }
    const existingSeparatorDot = existingChildren.separatorDot;
    const createdSeparatorDot = createdChildren.separatorDot;
    if (createdSeparatorDot && existingSeparatorDot) {
        if (syncClass(existingSeparatorDot, createdSeparatorDot)) {
            changed = true;
        }
        if (syncAttributes({ target: existingSeparatorDot, source: createdSeparatorDot })) {
            changed = true;
        }
    } else if (createdSeparatorDot) {
        const anchor = existingChildren.preview ?? existingChildren.duration ?? existingChildren.stopButton ?? existingChildren.closeButton;
        existingHeader.insertBefore(createdSeparatorDot.cloneNode(true), anchor);
        changed = true;
    } else if (existingSeparatorDot) {
        existingSeparatorDot.remove();
        changed = true;
    }
    if (patchInlineActivityPreviewNode(existingHeader, createdHeader)) {
        changed = true;
    }
    if (patchDurationNode(existingHeader, createdHeader)) {
        changed = true;
    }
    const stopRequested = activity instanceof HTMLElement && activity.getAttribute(INLINE_ACTIVITY_STOP_REQUESTED_ATTRIBUTE) === 'true';
    if (!collapsed || callChanged || Boolean(existingChildren.stopButton) !== Boolean(createdChildren.stopButton) || Boolean(existingChildren.closeButton) !== Boolean(createdChildren.closeButton)) {
        const actionChildren = resolveHeaderChildren(existingHeader, true);
        if (syncHeaderChildNode({ existingHeader, existingNode: actionChildren.stopButton, createdNode: stopRequested ? null : createdChildren.stopButton, anchor: actionChildren.closeButton, presence: true })) {
            changed = true;
        }
        const refreshedActionChildren = resolveHeaderChildren(existingHeader, true);
        if (syncHeaderChildNode({ existingHeader, existingNode: refreshedActionChildren.closeButton, createdNode: createdChildren.closeButton, anchor: null, presence: true })) {
            changed = true;
        }
    }
    if (activity instanceof HTMLElement) {
        reapplyInlineActivityDetailsPendingChrome(activity);
    }
    const finalChildren = resolveHeaderChildren(existingHeader);
    const separatorDot = finalChildren.separatorDot;
    const preview = finalChildren.preview;
    if (separatorDot && preview && separatorDot.nextSibling !== preview) {
        existingHeader.insertBefore(preview, separatorDot.nextSibling);
        changed = true;
    }
    const duration = finalChildren.duration;
    const stopButton = finalChildren.stopButton;
    const closeButton = finalChildren.closeButton;
    if (stopButton && closeButton && stopButton.nextSibling !== closeButton) {
        existingHeader.insertBefore(stopButton, closeButton);
        changed = true;
    }
    const firstActionButton = stopButton ?? closeButton;
    if (firstActionButton) {
        if (moveBeforeAnchorIfAfter(existingHeader, separatorDot, firstActionButton)) {
            changed = true;
        }
        if (moveBeforeAnchorIfAfter(existingHeader, preview, firstActionButton)) {
            changed = true;
        }
        if (moveBeforeAnchorIfAfter(existingHeader, duration, firstActionButton)) {
            changed = true;
        }
    }
    if (closeButton) {
        if (moveBeforeAnchorIfAfter(existingHeader, stopButton, closeButton)) {
            changed = true;
        }
    }
    return changed;
};

const patchInlineActivityHeaderChildrenInPlace = (existingHeader: HTMLElement, createdHeader: HTMLElement): boolean => {
    const activity = existingHeader.closest('.inline-activity');
    const animateToolPreview = activity instanceof HTMLElement && ownsToolPreviewEntrance(activity);
    const previousPreview = animateToolPreview ? resolveHeaderChildren(existingHeader).preview : null;
    const previousText = previousPreview === null ? null : (resolveInlineActivityPreviewText(previousPreview)?.textContent ?? null);
    const commit = (): boolean => applyInlineActivityHeaderChildrenPatch(existingHeader, createdHeader);
    const collapsed = activity?.getAttribute('data-collapsed') === 'true';
    const changed = collapsed ? patchCollapsedHeader(existingHeader, createdHeader, commit) : commit();
    if (animateToolPreview && changed && (!collapsed || !previousText)) {
        const preview = resolveHeaderChildren(existingHeader).preview;
        const text = preview === null ? null : resolveInlineActivityPreviewText(preview);
        if (text instanceof HTMLElement && text.textContent && text.textContent !== previousText) preparePresenceEnter(text, true)();
    }
    return changed;
};

export { patchInlineActivityHeaderChildrenInPlace };
