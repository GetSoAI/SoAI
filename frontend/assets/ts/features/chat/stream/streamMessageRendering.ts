/* SoAI - Chat feature stream message rendering [frontend/assets/ts/features/chat/stream/streamMessageRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { cancelLoadingActivityTransition } from '@features/chat/message/loadingActivityToggleRegistry.ts';
import { renderCollapsedLoadingMessageContent } from '@features/chat/stream/streamMessageCollapsedLoading.ts';
import { shouldUseInvisibleTimelineActivityFastPath } from '@features/chat/stream/streamActivityFastPath.ts';
import { hasCollapsedLoadingStructure, shouldRenderCollapsedLoadingSummary, shouldSkipStreamingTextDeltaPatch } from '@features/chat/stream/streamMessageRenderMode.ts';
import { resetStreamingRenderCache, syncStreamingMessagePassiveState } from '@features/chat/stream/streamMessageRenderState.ts';
import type { RenderStreamingMessageContentArguments, RenderStreamingMessageContentResult } from '@features/chat/stream/streamMessageRenderingContracts.ts';
import { canApplyVerifiedStreamingTextAppend, renderActiveStreamingMessageContent, renderVerifiedStreamingTextAppend } from '@features/chat/stream/streamMessageStreamingContent.ts';
import { applyKeyedScrollableState, readKeyedScrollableState } from '@features/chat/stream/streamScrollableState.ts';

const renderStreamingMessageContent = (inputArguments: RenderStreamingMessageContentArguments): RenderStreamingMessageContentResult => {
    const target = inputArguments.cached.messageText;
    if (!(target instanceof HTMLElement)) {
        return {
            handled: false,
            invalidatedCache: true,
            requiresActivityDurationReconcile: true,
            updatedMarkup: false,
            target: null
        };
    }

    if (inputArguments.patchType !== 'passive-state' && inputArguments.patchType !== 'none') {
        cancelLoadingActivityTransition(target);
    }
    const mountedMode = hasCollapsedLoadingStructure(target) ? 'collapsedLoading' : 'streaming';
    if (inputArguments.cached.renderMode !== null && inputArguments.cached.renderMode !== mountedMode) {
        resetStreamingRenderCache(inputArguments.cached);
        inputArguments.cached.lastCollapsedLoadingHtml = null;
    }

    const renderCollapsed = shouldRenderCollapsedLoadingSummary(inputArguments.message, inputArguments.messageManager);
    if (!renderCollapsed && (shouldUseInvisibleTimelineActivityFastPath(inputArguments, target) || shouldSkipStreamingTextDeltaPatch({ message: inputArguments.message, patchType: inputArguments.patchType, target, cached: inputArguments.cached }))) {
        const result: RenderStreamingMessageContentResult = {
            handled: true,
            invalidatedCache: false,
            requiresActivityDurationReconcile: true,
            updatedMarkup: syncStreamingMessagePassiveState({ message: inputArguments.message, target, messageManager: inputArguments.messageManager, cached: inputArguments.cached }),
            target
        };
        inputArguments.cached.lastRenderedAssistantRevision = inputArguments.assistantRevision;
        return result;
    }

    let result: RenderStreamingMessageContentResult;
    if (!renderCollapsed && canApplyVerifiedStreamingTextAppend(inputArguments, target)) {
        result = renderVerifiedStreamingTextAppend(inputArguments, target);
    } else {
        const scrollState = readKeyedScrollableState(target, 'assistant-previews');
        result = renderCollapsed ? renderCollapsedLoadingMessageContent(inputArguments, target) : renderActiveStreamingMessageContent(inputArguments, target);
        if (result.updatedMarkup) applyKeyedScrollableState(target, scrollState, { scope: 'assistant-previews', followNewPreviews: true });
    }
    inputArguments.cached.lastRenderedAssistantRevision = result.handled && !result.invalidatedCache ? inputArguments.assistantRevision : null;
    return result;
};

export { renderStreamingMessageContent };
