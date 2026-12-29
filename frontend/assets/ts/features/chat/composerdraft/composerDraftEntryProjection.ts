/* SoAI - Chat composer draft projection [frontend/assets/ts/features/chat/composerdraft/composerDraftEntryProjection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { stableJsonStringify } from '@core/serialization/json.ts';
import { MAX_CHAT_COMPOSER_TEXT_LENGTH } from '@core/chat/protocols.ts';
import { unicodeCodePointLength } from '@core/primitives/text.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import type { ChatAttachment } from '@features/chat/ChatTypes.ts';
import { buildSoaiFileContentPartFromAttachment, hasCanonicalSoaiFileMetadata, serializeSoaiFileContentPart } from '@features/chat/attachments/soaiFileContentPart.ts';
import { isSoaiPathDraftRecord, serializeSoaiPathDraftRecord } from '@features/chat/attachments/soaiPathDraftRecords.ts';
import type { ComposerDraftProjection } from '@features/chat/composerdraft/composerDraftTypes.ts';

const projectDraftEntries = (attachments: readonly ChatAttachment[]): JsonValue[] => {
    const entries: JsonValue[] = [];
    for (const attachment of attachments) {
        if (isSoaiPathDraftRecord(attachment.soaiPathRecord)) {
            entries.push(serializeSoaiPathDraftRecord(attachment.soaiPathRecord));
            continue;
        }
        if (attachment.state === 'staged' && hasCanonicalSoaiFileMetadata(attachment)) {
            entries.push(serializeSoaiFileContentPart(buildSoaiFileContentPartFromAttachment(attachment)));
        }
    }
    return entries;
};

const buildProjectionSignature = (text: string, sourceText: string, attachmentContent: readonly JsonValue[]): string => stableJsonStringify({ text, sourceText, attachmentContent: attachmentContent });

const isProjectionEmpty = (projection: ComposerDraftProjection): boolean => projection.text === '' && projection.attachmentContent.length === 0;

const composerTextTooLong = (text: string): boolean => unicodeCodePointLength(text) > MAX_CHAT_COMPOSER_TEXT_LENGTH;

const projectComposerDraft = (inputArguments: { conversationId: string | null; text: string; sourceText: string; attachments: readonly ChatAttachment[] }): ComposerDraftProjection => {
    const attachmentContent = projectDraftEntries(inputArguments.attachments);
    return {
        conversationId: inputArguments.conversationId,
        text: inputArguments.text,
        sourceText: inputArguments.sourceText,
        attachmentContent,
        signature: buildProjectionSignature(inputArguments.text, inputArguments.sourceText, attachmentContent),
        textTooLong: composerTextTooLong(inputArguments.text) || composerTextTooLong(inputArguments.sourceText)
    };
};

export { composerTextTooLong, buildProjectionSignature, isProjectionEmpty, projectComposerDraft };
