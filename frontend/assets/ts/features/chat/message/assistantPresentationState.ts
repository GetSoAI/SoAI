/* SoAI - Chat assistant presentation state carried across authoritative snapshots [frontend/assets/ts/features/chat/message/assistantPresentationState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ChatMessage } from '@features/chat/ChatTypes.ts';
import { cloneCollapsedOverrideRecord } from '@features/chat/assistanteventtimeline/collapsedOverrideRecords.ts';
import { preserveContentPreviewFeedback } from '@features/chat/contentPreviewFeedbackState.ts';
import { hasTerminalAssistantState } from '@features/chat/message/assistantTerminalState.ts';
import { compareProjectionFreshness } from '@features/chat/toolactivity/toolProjectionFreshness.ts';

const OVERRIDE_FIELDS: readonly ('inlineThinkingCollapsedByCallId' | 'inlineToolCollapsedByCallId')[] = ['inlineThinkingCollapsedByCallId', 'inlineToolCollapsedByCallId'];

const preserveAssistantPresentationState = (source: ChatMessage, target: ChatMessage): void => {
    for (const field of OVERRIDE_FIELDS) {
        const record = cloneCollapsedOverrideRecord(source[field]) ?? cloneCollapsedOverrideRecord(target[field]);
        if (record === null) delete target[field];
        else target[field] = record;
    }
    preserveContentPreviewFeedback(source, target);
    if (source === target || source.timestamp !== target.timestamp || source.assistantTurnAtMs !== target.assistantTurnAtMs || source.modelVariantIndex !== target.modelVariantIndex || hasTerminalAssistantState(target)) return;
    const sourceProjections = source.toolCallProjections;
    if (sourceProjections === undefined || target.toolCallProjections === undefined) return;
    target.toolCallProjections = target.toolCallProjections.map((projection) => {
        if (projection.toolName !== 'wait' || projection.status !== 'running') return projection;
        const previous = sourceProjections.find((item) => item.callId === projection.callId && item.toolName === 'wait' && item.status === 'running');
        return previous !== undefined && compareProjectionFreshness(projection, previous) > 0 ? previous : projection;
    });
};

export { preserveAssistantPresentationState };
