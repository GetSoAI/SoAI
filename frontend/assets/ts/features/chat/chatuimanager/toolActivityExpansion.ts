/* SoAI - Tool activity expansion hydration for chat UI manager [frontend/assets/ts/features/chat/chatuimanager/toolActivityExpansion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { resolveHTMLElement } from '@core/dom/patching.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import { isNonNegativeInteger, isString } from '@core/typeGuards.ts';
import { resolveActivityGroupCollapsedKey } from '@features/chat/assistanteventtimeline/timelineIndexResolution.ts';
import type { ChatMessage } from '@features/chat/ChatTypes.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';
import { detailsRootHasPopulatedContent, inlineActivityDetailsIdentitiesMatch, readInlineActivityDetailsRootSignature, readInlineActivityDetailsSignature, resolveInlineActivityDetailsIdentity, writeInlineActivityDetailsSignature } from '@features/chat/message/inlineActivityDetailsLifecycle.ts';
import { INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE, resolveDirectInlineActivityDetailsRoot, resolveInlineActivityDetailsSignatureFromMessage, type InlineActivityDetailsIdentity } from '@features/chat/message/inlineActivityDetailsIdentity.ts';
import { cancelInlineActivityDetailsMotion } from '@features/chat/message/inlineActivityDetailsMotion.ts';
import { withAssistantViewportStability } from '@features/chat/message/assistantViewportStability.ts';
import { beginInlineActivityDetailsPendingState, completeInlineActivityDetailsOpenState, resetInlineActivityDetailsClosedState } from '@features/chat/message/inlineActivityDetailsPendingState.ts';
import { normalizeMessageDomId } from '@features/chat/message/messageDomIds.ts';
import { canRequestPersistedToolCallSnapshot } from '@features/chat/toolactivity/toolCallSnapshotEligibility.ts';
import { upsertToolCallProjection } from '@features/chat/toolactivity/toolProjectionMutation.ts';
import { messageContainsToolMediaHydrationCandidate } from '@features/chat/toolactivity/toolDetailsHydrationPolicy.ts';

type InlineActivityExpectedType = 'inline_tool_activity' | 'inline_thinking_activity';

interface ToolMediaOwner {
    callId: string;
    conversationId: string;
    messageId: string;
    message: ChatMessage;
}

interface ResolvedActivityToggleContext extends ToolMediaOwner {
    item: HTMLElement;
    expectedType: InlineActivityExpectedType;
    identity: InlineActivityDetailsIdentity;
}

const resolveActivityItemByIdentity = (context: ChatUIManagerContext, identity: InlineActivityDetailsIdentity): HTMLElement | null => {
    const messageRoots = context.dependencies.queryUI('.chat-message.assistant');
    for (const messageRoot of messageRoots) {
        if (!(messageRoot instanceof HTMLElement)) {
            continue;
        }
        if (normalizeMessageDomId(context.dependencies.dom.getData(messageRoot, 'id') ?? '') !== identity.messageDomId) {
            continue;
        }
        const activityItems = context.dependencies.queryUI('.inline-activity', messageRoot);
        for (const activityItem of activityItems) {
            if (!(activityItem instanceof HTMLElement)) {
                continue;
            }
            const activityIdentity = resolveInlineActivityDetailsIdentity(activityItem, identity.conversationId);
            if (activityIdentity !== null && inlineActivityDetailsIdentitiesMatch(activityIdentity, identity)) {
                return activityItem;
            }
        }
    }
    return null;
};

const resolveActivityMessage = (context: ChatUIManagerContext, item: HTMLElement): Omit<ToolMediaOwner, 'callId'> | null => {
    const messageElement = item.closest('.chat-message.assistant');
    if (!(messageElement instanceof HTMLElement)) {
        return null;
    }
    const conversation = context.dependencies.session.getCurrentConversation();
    const conversationId = conversation?.id;
    if (!conversation || !isString(conversationId) || !conversationId.trim()) {
        return null;
    }
    const messageId = normalizeMessageDomId(context.dependencies.dom.getData(messageElement, 'id') ?? '');
    const reference = messageId ? context.dependencies.messageManager.resolveMessageReference(conversation, messageId) : { message: null };
    return reference.message ? { conversationId: conversationId.trim(), messageId, message: reference.message } : null;
};

const resolveActivityToggleContext = (context: ChatUIManagerContext, item: HTMLElement): ResolvedActivityToggleContext | null => {
    const callId = toTrimmedString(item.getAttribute('data-call-id'));
    const owner = callId ? resolveActivityMessage(context, item) : null;
    if (owner === null) {
        return null;
    }
    const identity = resolveInlineActivityDetailsIdentity(item, owner.conversationId);
    if (identity === null) {
        return null;
    }
    return {
        item,
        callId,
        ...owner,
        expectedType: identity.expectedType,
        identity
    };
};

const resolveCurrentActivityToggleContext = (context: ChatUIManagerContext, identity: InlineActivityDetailsIdentity): ResolvedActivityToggleContext | null => {
    const currentItem = resolveActivityItemByIdentity(context, identity);
    return currentItem === null ? null : resolveActivityToggleContext(context, currentItem);
};

const toolNeedsMediaHydration = (owner: ToolMediaOwner): boolean => canRequestPersistedToolCallSnapshot(owner.callId) && messageContainsToolMediaHydrationCandidate(owner.message, owner.callId);

const toolActivityNeedsImageHydration = (resolved: ResolvedActivityToggleContext): boolean => resolved.expectedType === 'inline_tool_activity' && toolNeedsMediaHydration(resolved);

const hydrateOmittedToolMedia = async (context: ChatUIManagerContext, owner: ToolMediaOwner): Promise<boolean> => {
    const assistantTurnAtMs = owner.message.assistantTurnAtMs;
    const modelVariantIndex = owner.message.modelVariantIndex;
    if (!isNonNegativeInteger(assistantTurnAtMs) || !isNonNegativeInteger(modelVariantIndex)) {
        return false;
    }
    const hydrated = await context.dependencies.hydrateToolImageProjection({
        conversationId: owner.conversationId,
        callId: owner.callId,
        assistantTurnAtMs,
        modelVariantIndex
    });
    if (hydrated === null || !upsertToolCallProjection(owner.message, hydrated)) {
        return false;
    }
    context.dependencies.messageManager.invalidateMessageProjectionCache(owner.message);
    context.dependencies.messageManager.invalidateMessageCache(owner.message);
    return true;
};

const updateCollapsedStateMap = (message: ChatMessage, fieldName: 'inlineToolCollapsedByCallId' | 'inlineThinkingCollapsedByCallId', callId: string, collapsed: boolean): void => {
    const rawMap = message[fieldName];
    const map = rawMap ? { ...rawMap } : {};
    map[callId] = collapsed;
    message[fieldName] = map;
};

const updateInlineActivityCollapsedState = (context: ChatUIManagerContext, resolved: ResolvedActivityToggleContext, collapsed: boolean): void => {
    if (resolved.expectedType === 'inline_thinking_activity') {
        updateCollapsedStateMap(resolved.message, 'inlineThinkingCollapsedByCallId', resolved.callId, collapsed);
    } else {
        updateCollapsedStateMap(resolved.message, 'inlineToolCollapsedByCallId', resolved.callId, collapsed);
    }
    context.dependencies.messageManager.invalidateMessageCache(resolved.message);
};

const updateActivityGroupCollapsedState = (context: ChatUIManagerContext, group: HTMLElement, collapsed: boolean): void => {
    const firstCallId = toTrimmedString(resolveHTMLElement('.inline-activity-group-members > [data-call-id]', group)?.getAttribute('data-call-id'));
    const owner = firstCallId ? resolveActivityMessage(context, group) : null;
    if (owner === null) {
        return;
    }
    updateCollapsedStateMap(owner.message, 'inlineToolCollapsedByCallId', resolveActivityGroupCollapsedKey(firstCallId), collapsed);
    context.dependencies.messageManager.invalidateMessageCache(owner.message);
};

const applyPendingStateToCurrentActivity = (originalItem: HTMLElement, currentItem: HTMLElement): void => {
    if (currentItem === originalItem) {
        return;
    }
    resetInlineActivityDetailsClosedState(originalItem);
    currentItem.setAttribute('data-collapsed', 'true');
    currentItem.setAttribute(INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE, 'true');
    currentItem.removeAttribute('data-collapsing');
    beginInlineActivityDetailsPendingState(currentItem);
};

const clearExpansionIntent = (item: HTMLElement): void => {
    resetInlineActivityDetailsClosedState(item);
};

const clearExpansionIntentForResolvedItems = (originalItem: HTMLElement, currentItem: HTMLElement): void => {
    clearExpansionIntent(originalItem);
    if (currentItem !== originalItem) {
        clearExpansionIntent(currentItem);
    }
};

const renderCurrentActivityDetails = (context: ChatUIManagerContext, resolved: ResolvedActivityToggleContext, currentResolved: ResolvedActivityToggleContext): boolean => {
    const currentSignature = resolveInlineActivityDetailsSignatureFromMessage({
        message: currentResolved.message,
        expectedType: currentResolved.expectedType,
        callId: currentResolved.callId,
        timelineSequenceIndex: currentResolved.identity.timelineSequenceIndex,
        nowMs: serverEpochMs()
    });
    if (!currentSignature) {
        clearExpansionIntentForResolvedItems(resolved.item, currentResolved.item);
        throw new Error('Inline activity details signature is required');
    }
    const currentDetails = resolveDirectInlineActivityDetailsRoot(currentResolved.item);
    const currentExistingSignature = currentDetails instanceof HTMLElement ? readInlineActivityDetailsRootSignature(currentDetails) : null;
    const currentDetailsHasContent = currentDetails instanceof HTMLElement && detailsRootHasPopulatedContent(currentDetails);
    const needsCurrentRender = !(currentDetails instanceof HTMLElement) || !currentDetailsHasContent || currentSignature !== currentExistingSignature;
    if (!needsCurrentRender) {
        clearExpansionIntentForResolvedItems(resolved.item, currentResolved.item);
        return false;
    }
    applyPendingStateToCurrentActivity(resolved.item, currentResolved.item);
    writeInlineActivityDetailsSignature(currentResolved.item, currentSignature);
    context.dependencies.messageManager.renderInlineActivityDetailsAsync({
        item: currentResolved.item,
        callId: currentResolved.callId,
        message: currentResolved.message,
        expectedType: currentResolved.expectedType,
        identity: currentResolved.identity,
        signature: currentSignature
    });
    return true;
};

const expandActivityDetailsAfterHydration = async (context: ChatUIManagerContext, resolved: ResolvedActivityToggleContext): Promise<void> => {
    await hydrateOmittedToolMedia(context, resolved);
    const currentResolved = resolveCurrentActivityToggleContext(context, resolved.identity);
    if (currentResolved === null) {
        clearExpansionIntent(resolved.item);
        return;
    }
    if (currentResolved.item.getAttribute(INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE) !== 'true') {
        return;
    }
    if (!renderCurrentActivityDetails(context, resolved, currentResolved)) {
        withAssistantViewportStability(currentResolved.item, () => {
            completeInlineActivityDetailsOpenState(currentResolved.item);
        });
    }
};

const abandonActivityExpansion = (context: ChatUIManagerContext, resolved: ResolvedActivityToggleContext, error: Error): void => {
    const currentResolved = resolveCurrentActivityToggleContext(context, resolved.identity);
    clearExpansionIntentForResolvedItems(resolved.item, currentResolved?.item ?? resolved.item);
    updateInlineActivityCollapsedState(context, resolved, true);
    errorHandler.warn('ChatUIManager', 'Tool activity details expansion failed', error);
};

const renderExpandedActivityDetails = (context: ChatUIManagerContext, resolved: ResolvedActivityToggleContext, existingSignature: string | null, existingDetailsHasContent: boolean): boolean => {
    const initialSignature = toTrimmedString(readInlineActivityDetailsSignature(resolved.item));
    if (!initialSignature) {
        throw new Error('Inline activity details signature is required');
    }
    const needsHydration = toolActivityNeedsImageHydration(resolved);
    const needsInitialRender = !existingDetailsHasContent || initialSignature !== existingSignature;
    if (!needsHydration && !needsInitialRender) {
        return false;
    }
    cancelInlineActivityDetailsMotion(resolved.item);
    resolved.item.setAttribute('data-collapsed', 'true');
    resolved.item.setAttribute(INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE, 'true');
    beginInlineActivityDetailsPendingState(resolved.item);
    if (needsHydration) {
        terminateHandledPromise(
            expandActivityDetailsAfterHydration(context, resolved).catch((error: Error): void => {
                abandonActivityExpansion(context, resolved, ensureError(error));
            })
        );
        return true;
    }
    const currentResolved = resolveCurrentActivityToggleContext(context, resolved.identity);
    if (currentResolved === null) {
        clearExpansionIntent(resolved.item);
        return true;
    }
    return renderCurrentActivityDetails(context, resolved, currentResolved);
};

export { hydrateOmittedToolMedia, renderExpandedActivityDetails, resolveActivityMessage, resolveActivityToggleContext, resolveCurrentActivityToggleContext, toolNeedsMediaHydration, updateActivityGroupCollapsedState, updateInlineActivityCollapsedState };
export type { ResolvedActivityToggleContext, ToolMediaOwner };
