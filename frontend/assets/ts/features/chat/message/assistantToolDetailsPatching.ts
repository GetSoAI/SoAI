/* SoAI - Chat feature assistant tool details patching [frontend/assets/ts/features/chat/message/assistantToolDetailsPatching.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { haveEqualChildNodes, syncElementShell, syncTextContent } from '@core/dom/patching.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { dom } from '@core/dom/dom.ts';
import { preserveBoundedVerticalResizeState } from '@core/dom/boundedVerticalResize.ts';
import { patchOrderedChildren } from '@core/dom/orderedChildPatching.ts';
import { insertOrReplaceAssistantDomChild, reconcileAssistantDom } from '@features/chat/message/assistantDomReconciler.ts';
import { resolveAssistantDomStateForPatch } from '@features/chat/message/assistantDomState.ts';
import { insertClonedElementWithAssistantState, patchElementChildren, removeElementWithAssistantState, replaceElementWithClonedAssistantState } from '@features/chat/message/assistantElementPatching.ts';
import { detailsRootHasPopulatedContent, inlineActivityDetailsSignatureIsCurrent, readInlineActivityDetailsRootSignature } from '@features/chat/message/inlineActivityDetailsLifecycle.ts';
import { resolveDirectInlineActivityDetailsRoot } from '@features/chat/message/inlineActivityDetailsIdentity.ts';
import { previewImagesRepresentSameMedia } from '@features/chat/message/multimediaPreviewImageIdentity.ts';
import { type ActivityPatchContext, type ActivityPatchHandler } from '@features/chat/message/assistantKeyedPatchContracts.ts';
import { patchSubagentResultSection } from '@features/chat/message/assistantSubagentResultDetailsPatching.ts';
import { preserveInlineToolDisclosures, resolveDisclosureBody, resolveDisclosureSummary } from '@features/chat/message/inlineToolDisclosure.ts';
import { applyKeyedScrollableStateWithBottomDefault, readKeyedScrollableState } from '@features/chat/stream/streamScrollableState.ts';
import { findDirectChildByClass } from '@core/dom/elementResolver.ts';

type DetailsSectionType = 'args' | 'diffs' | 'result' | 'error' | 'output-limit' | 'actions' | 'status' | 'subagent-prompt' | 'subagent-status';
type ToolResultChildType = 'label' | 'media' | 'meta' | 'pre' | 'primary' | 'diagnostics' | 'source-positions' | 'search' | 'shell';

const INLINE_TOOL_IMAGE_PRESERVED_ATTRIBUTES = new Set(['src', 'srcset', 'sizes', 'data-media-load-state', 'data-media-open-source-url', 'data-media-preview-url', 'data-media-download-url', 'data-media-source-type', 'data-media-source-value']);
const DISCLOSURE_OPEN_ATTRIBUTE = new Set(['open']);
const DISCLOSURE_EXPANDED_ATTRIBUTE = new Set(['aria-expanded']);

const resolveSectionType = (section: HTMLElement): DetailsSectionType | null => {
    if (section.classList.contains('inline-tool-args')) return 'args';
    if (section.classList.contains('inline-tool-subagent-prompt')) return 'subagent-prompt';
    if (section.classList.contains('inline-tool-subagent-status')) return 'subagent-status';
    if (section.classList.contains('inline-tool-code-diffs')) return 'diffs';
    if (section.classList.contains('inline-tool-result')) return 'result';
    if (section.classList.contains('inline-tool-error')) return 'error';
    if (section.classList.contains('inline-tool-output-truncated')) return 'output-limit';
    if (section.classList.contains('inline-tool-detail-actions')) return 'actions';
    if (section.classList.contains('inline-tool-status-summary')) return 'status';
    return null;
};

const resolveDirectThinkingPhase = (detailsRoot: HTMLElement): HTMLElement | null => {
    for (const child of Array.from(detailsRoot.children)) {
        if (!(child instanceof HTMLElement)) {
            continue;
        }
        if (child.classList.contains('message-thinking-phase')) {
            return child;
        }
    }
    return null;
};

const resolveToolResultChildType = (child: HTMLElement): ToolResultChildType | null => {
    if (child.classList.contains('inline-tool-label')) return 'label';
    if (child.classList.contains('inline-tool-result-media')) return 'media';
    if (child.classList.contains('inline-tool-source-positions')) return 'source-positions';
    if (child.classList.contains('inline-tool-result-meta')) return 'meta';
    if (child.classList.contains('inline-tool-result-primary')) return 'primary';
    if (child.classList.contains('inline-tool-diagnostics')) return 'diagnostics';
    if (child.classList.contains('inline-tool-search-results')) return 'search';
    if (child.classList.contains('inline-tool-shell')) return 'shell';
    if (child.tagName.toLowerCase() === 'pre') return 'pre';
    return null;
};

const resolveDirectImage = (root: HTMLElement): HTMLImageElement | null => {
    for (const child of Array.from(root.children)) {
        if (child instanceof HTMLImageElement) {
            return child;
        }
    }
    return null;
};

const patchInlineToolResultMedia = (existingChild: HTMLElement, createdChild: HTMLElement, context: ActivityPatchContext): boolean => {
    const existingFigure = findDirectChildByClass(existingChild, 'inline-tool-image');
    const createdFigure = findDirectChildByClass(createdChild, 'inline-tool-image');
    if (existingFigure === null || createdFigure === null) {
        const existingVideoFigure = findDirectChildByClass(existingChild, 'inline-tool-video');
        const createdVideoFigure = findDirectChildByClass(createdChild, 'inline-tool-video');
        const existingVideo = existingVideoFigure?.firstElementChild?.nextElementSibling;
        const createdVideo = createdVideoFigure?.firstElementChild?.nextElementSibling;
        if (existingVideoFigure !== null && createdVideoFigure !== null && existingVideo instanceof HTMLVideoElement && createdVideo instanceof HTMLVideoElement && existingVideo.hasAttribute('src') && existingVideo.dataset['toolVideoBase64'] === createdVideo.dataset['toolVideoBase64'] && existingVideo.dataset['toolVideoContentType'] === createdVideo.dataset['toolVideoContentType']) {
            const shellChanged = syncElementShell({ target: existingChild, source: createdChild });
            return reconcileChildNodes(existingChild, Array.from(createdChild.childNodes), { preservedSourceByElement: new Map([[existingVideoFigure, createdVideoFigure]]) }) || shellChanged;
        }
        return patchElementChildren(existingChild, createdChild, context);
    }
    const existingImage = resolveDirectImage(existingFigure);
    const createdImage = resolveDirectImage(createdFigure);
    if (existingImage === null || createdImage === null || !previewImagesRepresentSameMedia(existingImage, createdImage)) {
        return patchElementChildren(existingChild, createdChild, context);
    }
    let changed = syncElementShell({ target: existingChild, source: createdChild });
    if (syncElementShell({ target: existingFigure, source: createdFigure })) {
        changed = true;
    }
    if (syncElementShell({ target: existingImage, source: createdImage, preservedAttributeNames: INLINE_TOOL_IMAGE_PRESERVED_ATTRIBUTES })) {
        changed = true;
    }
    return changed;
};

const patchScrollableDetailsSection = (existingChild: HTMLElement, createdChild: HTMLElement, context: ActivityPatchContext): boolean => {
    const preservedScroll = readKeyedScrollableState(existingChild);
    const changed = patchElementChildren(existingChild, createdChild, context);
    applyKeyedScrollableStateWithBottomDefault(existingChild, preservedScroll, existingChild);
    return changed;
};

const patchToolDisclosure = (existing: HTMLElement, created: HTMLElement, context: ActivityPatchContext): boolean | null => {
    if (!(existing instanceof HTMLDetailsElement) || !(created instanceof HTMLDetailsElement) || existing.dataset['toolDisclosureKey'] !== created.dataset['toolDisclosureKey']) return null;
    const summary = resolveDisclosureSummary(existing);
    const requestedSummary = resolveDisclosureSummary(created);
    const body = resolveDisclosureBody(existing);
    const requestedBody = resolveDisclosureBody(created);
    if (summary === null || requestedSummary === null || body === null || requestedBody === null) return null;
    const shellChanged = syncElementShell({ target: existing, source: created, preservedAttributeNames: DISCLOSURE_OPEN_ATTRIBUTE });
    const summaryShellChanged = syncElementShell({ target: summary, source: requestedSummary, preservedAttributeNames: DISCLOSURE_EXPANDED_ATTRIBUTE });
    const summaryChanged = syncTextContent(summary, requestedSummary.textContent ?? '') || summaryShellChanged;
    if (haveEqualChildNodes(body, requestedBody)) return shellChanged || summaryChanged;
    reconcileAssistantDom({ target: body, source: requestedBody, mode: 'retainedChildren', state: context.assistantDomState });
    return true;
};

const patchMountedShell = (existing: HTMLElement, created: HTMLElement, context: ActivityPatchContext): boolean | null => {
    const selector = ':scope > .inline-tool-shell-frame > .inline-tool-shell-screen > .inline-tool-shell-emulator';
    const currentSlot = dom.resolve(selector, existing);
    const requestedSlot = dom.resolve(selector, created);
    if (currentSlot === null || requestedSlot === null || currentSlot.firstElementChild === null) return null;
    const currentOutput = dom.resolve('[data-field-key="output"] pre', existing);
    const requestedOutput = dom.resolve('[data-field-key="output"] pre', created);
    if (currentOutput instanceof HTMLElement && requestedOutput instanceof HTMLElement) requestedOutput.hidden = currentOutput.hidden;
    const preserved = new Map([[currentSlot, requestedSlot]]);
    const currentDetails = findDirectChildByClass(existing, 'inline-tool-disclosure');
    const requestedDetails = findDirectChildByClass(created, 'inline-tool-disclosure');
    let disclosureChanged = false;
    if (currentDetails !== null && requestedDetails !== null) {
        const patched = patchToolDisclosure(currentDetails, requestedDetails, context);
        if (patched !== null) {
            preserved.set(currentDetails, requestedDetails);
            disclosureChanged = patched;
        }
    }
    const shellChanged = syncElementShell({ target: existing, source: created });
    return reconcileChildNodes(existing, Array.from(created.childNodes), { childKeyAttribute: 'data-shell-frame-part', preservedSourceByElement: preserved }) || shellChanged || disclosureChanged;
};

const patchToolResultSection = (existingChild: HTMLElement, createdChild: HTMLElement, context: ActivityPatchContext): boolean => {
    const preservedScroll = readKeyedScrollableState(existingChild);
    let changed = syncElementShell({ target: existingChild, source: createdChild });
    if (
        patchOrderedChildren({
            existingParent: existingChild,
            createdParent: createdChild,
            resolveChildKey: resolveToolResultChildType,
            insertChild: (parent, child, anchor) => insertClonedElementWithAssistantState(parent, child, anchor, context),
            patchChild: (existingResultChild, createdResultChild, childType) => {
                if (childType === 'media') return patchInlineToolResultMedia(existingResultChild, createdResultChild, context);
                if (childType === 'shell') {
                    const patched = patchMountedShell(existingResultChild, createdResultChild, context);
                    if (patched !== null) return patched;
                }
                if (childType === 'meta') {
                    const patched = patchToolDisclosure(existingResultChild, createdResultChild, context);
                    if (patched !== null) return patched;
                }
                return patchElementChildren(existingResultChild, createdResultChild, context);
            },
            removeChild: (existingResultChild) => removeElementWithAssistantState(existingResultChild, context),
            replaceUnsupportedChildren: () => patchScrollableDetailsSection(existingChild, createdChild, context)
        })
    ) {
        changed = true;
    }
    applyKeyedScrollableStateWithBottomDefault(existingChild, preservedScroll, existingChild);
    return changed;
};

const shouldSkipCurrentDetailsPatch = (activity: HTMLElement, existingDetails: HTMLElement, createdDetails: HTMLElement): boolean => {
    const createdSignature = readInlineActivityDetailsRootSignature(createdDetails);
    const existingSignature = readInlineActivityDetailsRootSignature(existingDetails);
    return createdSignature !== null && existingSignature === createdSignature && inlineActivityDetailsSignatureIsCurrent(activity, existingDetails);
};

const patchInlineActivityDetailsContent = (existingDetails: HTMLElement, createdDetails: HTMLElement, patchActivity: ActivityPatchHandler, context: ActivityPatchContext, applyStreamingReveal: boolean): boolean => {
    preserveBoundedVerticalResizeState(existingDetails, createdDetails);
    preserveInlineToolDisclosures(existingDetails, createdDetails);
    let changed = syncElementShell({ target: existingDetails, source: createdDetails });

    const existingThinking = resolveDirectThinkingPhase(existingDetails);
    const createdThinking = resolveDirectThinkingPhase(createdDetails);
    if (existingThinking || createdThinking) {
        const preservedDetailsScroll = readKeyedScrollableState(existingDetails);
        if (!existingThinking || !createdThinking) {
            const patched = patchElementChildren(existingDetails, createdDetails, context);
            applyKeyedScrollableStateWithBottomDefault(existingDetails, preservedDetailsScroll, existingDetails);
            return patched;
        }
        if (patchElementChildren(existingThinking, createdThinking, context)) {
            changed = true;
        }
        applyKeyedScrollableStateWithBottomDefault(existingDetails, preservedDetailsScroll, existingDetails);
        return changed;
    }

    const preservedDetailsScroll = readKeyedScrollableState(existingDetails);
    if (
        patchOrderedChildren({
            existingParent: existingDetails,
            createdParent: createdDetails,
            resolveChildKey: resolveSectionType,
            insertChild: (parent, child, anchor) => insertClonedElementWithAssistantState(parent, child, anchor, context),
            patchChild: (existingChild, createdChild, sectionType) => {
                if (existingChild.tagName !== createdChild.tagName) {
                    const focused = existingChild.contains(existingChild.ownerDocument.activeElement);
                    const replacement = replaceElementWithClonedAssistantState(existingChild, createdChild, context);
                    const summary = focused && replacement instanceof HTMLDetailsElement ? dom.resolve('summary', replacement) : null;
                    if (summary instanceof HTMLElement) summary.focus({ preventScroll: true });
                    return true;
                }
                const subagentResultPatched = sectionType === 'result' ? patchSubagentResultSection(existingChild, createdChild, patchActivity, context, applyStreamingReveal) : null;
                if (subagentResultPatched !== null) {
                    return subagentResultPatched;
                }
                if (sectionType === 'result') {
                    return patchToolResultSection(existingChild, createdChild, context);
                }
                if (sectionType === 'args' || sectionType === 'diffs' || sectionType === 'subagent-prompt' || sectionType === 'subagent-status') {
                    const patched = patchToolDisclosure(existingChild, createdChild, context);
                    if (patched !== null) return patched;
                    return patchScrollableDetailsSection(existingChild, createdChild, context);
                }
                return patchElementChildren(existingChild, createdChild, context);
            },
            removeChild: (existingChild) => removeElementWithAssistantState(existingChild, context),
            replaceUnsupportedChildren: () => patchElementChildren(existingDetails, createdDetails, context)
        })
    ) {
        changed = true;
    }
    applyKeyedScrollableStateWithBottomDefault(existingDetails, preservedDetailsScroll, existingDetails);
    return changed;
};

const patchToolDetailsMarkup = (inputArguments: { existing: HTMLElement; created: HTMLElement; patchActivity: ActivityPatchHandler; assistantDomState: ActivityPatchContext['assistantDomState']; preserveOpenDetails: boolean; applyStreamingReveal?: boolean }): boolean => {
    const existingDetails = resolveDirectInlineActivityDetailsRoot(inputArguments.existing);
    const createdDetails = resolveDirectInlineActivityDetailsRoot(inputArguments.created);
    if (!existingDetails && !createdDetails) {
        return false;
    }
    if (!createdDetails) {
        if (!existingDetails) {
            return false;
        }
        if (inputArguments.preserveOpenDetails && (inputArguments.existing.getAttribute('data-collapsed') !== 'true' || inputArguments.existing.getAttribute('data-collapsing') === 'true') && detailsRootHasPopulatedContent(existingDetails)) {
            return false;
        }
        removeElementWithAssistantState(existingDetails, { assistantDomState: inputArguments.assistantDomState });
        inputArguments.existing.removeAttribute('data-collapsing');
        inputArguments.existing.setAttribute('data-collapsed', 'true');
        return true;
    }
    if (!existingDetails) {
        const assistantDomState = resolveAssistantDomStateForPatch(inputArguments.existing, inputArguments.assistantDomState);
        if (assistantDomState) {
            insertOrReplaceAssistantDomChild({ parent: inputArguments.existing, element: createdDetails, anchor: null, state: assistantDomState });
        } else {
            inputArguments.existing.appendChild(createdDetails);
        }
        return true;
    }
    if (shouldSkipCurrentDetailsPatch(inputArguments.existing, existingDetails, createdDetails)) {
        return false;
    }
    return patchInlineActivityDetailsContent(existingDetails, createdDetails, inputArguments.patchActivity, { assistantDomState: inputArguments.assistantDomState }, inputArguments.applyStreamingReveal === true);
};

export { patchInlineActivityDetailsContent, patchToolDetailsMarkup };
