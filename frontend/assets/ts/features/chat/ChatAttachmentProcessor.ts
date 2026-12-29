/* SoAI - Chat feature attachment processor [frontend/assets/ts/features/chat/ChatAttachmentProcessor.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { runBackgroundFileTransfer } from '@core/api/backgroundFileTransfer.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { isString } from '@core/typeGuards.ts';
import type { ChatAttachment } from '@features/chat/ChatTypes.ts';
import type { PhysicalAttachmentPayload } from '@core/realtime/eventcontracts/attachmentContracts.ts';
import { applyPhysicalAttachmentPayloadToChatAttachment, mapPhysicalAttachmentResponse } from '@features/chat/attachments/physicalAttachmentPayload.ts';
import type { ChatPageApi } from '@features/chat/pagecontracts/types.ts';

const resolveClientAttachmentId = (attachment: ChatAttachment): string => {
    if (isString(attachment.clientAttachmentId) && attachment.clientAttachmentId.trim()) {
        return attachment.clientAttachmentId.trim();
    }
    const clientAttachmentId = attachment.id.trim();
    attachment.clientAttachmentId = clientAttachmentId;
    return clientAttachmentId;
};

const resolveClientRequestId = (attachment: ChatAttachment): string => {
    if (isString(attachment.clientRequestId) && attachment.clientRequestId.trim()) {
        return attachment.clientRequestId.trim();
    }
    const clientRequestId = generateSecureId({ prefix: 'chat_attachment_req', separator: '_' });
    attachment.clientRequestId = clientRequestId;
    return clientRequestId;
};

class ChatAttachmentProcessor {
    readonly #api: ChatPageApi;
    readonly #processing = new Map<string, { controller: AbortController; task: Promise<PhysicalAttachmentPayload | null> }>();

    constructor(api: ChatPageApi) {
        if (!api) {
            throw new Error('ChatAttachmentProcessor requires a chat page host');
        }
        this.#api = api;
    }

    async processAttachment(attachment: ChatAttachment, conversationId: string): Promise<PhysicalAttachmentPayload | null> {
        const file = attachment.file;
        if (!attachment || !file) {
            return null;
        }
        const existing = this.#processing.get(attachment.id);
        if (existing !== undefined) return existing.task;
        attachment.parseStatus = 'processing';
        attachment.parseError = '';
        const abortController = new AbortController();

        const finalizeTask = async (): Promise<PhysicalAttachmentPayload | null> => {
            try {
                return await this.#stageAttachment(attachment, file, conversationId, abortController.signal);
            } finally {
                this.#processing.delete(attachment.id);
            }
        };

        const task = finalizeTask();
        this.#processing.set(attachment.id, { controller: abortController, task });
        return task;
    }

    abortAttachment(attachmentId: string): void {
        this.#processing.get(attachmentId)?.controller.abort();
    }

    async #stageAttachment(attachment: ChatAttachment, file: File, conversationId: string, signal: AbortSignal): Promise<PhysicalAttachmentPayload> {
        const clientAttachmentId = resolveClientAttachmentId(attachment);
        const clientRequestId = resolveClientRequestId(attachment);
        const request = runBackgroundFileTransfer(() =>
            this.#api.webui.chat.attachments.stage(
                conversationId,
                {
                    file,
                    displayName: attachment.name,
                    source: attachment.draftSource === 'camera' ? 'composer_camera' : 'composer_picker',
                    clientAttachmentId,
                    clientRequestId
                },
                { signal }
            )
        );
        const response = await raceWithAbortSignal(request, signal);
        throwIfAborted(signal);
        const payload = mapPhysicalAttachmentResponse(response);
        applyPhysicalAttachmentPayloadToChatAttachment(attachment, conversationId, payload);
        return payload;
    }

    async waitForAttachments(attachments: readonly ChatAttachment[]): Promise<void> {
        await Promise.allSettled(attachments.map((attachment) => this.#processing.get(attachment.id)?.task));
    }
}

export { ChatAttachmentProcessor };
export type { PhysicalAttachmentPayload };
