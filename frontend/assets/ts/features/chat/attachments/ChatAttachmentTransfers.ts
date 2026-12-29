/* SoAI - Conversation attachment previews from shared transfer tasks [frontend/assets/ts/features/chat/attachments/ChatAttachmentTransfers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ConversationAttachmentChangedEvent } from '@core/realtime/eventcontracts/attachmentContracts.ts';
import { chatAttachmentFromPhysicalPayload } from '@features/chat/attachments/chatAttachmentFromPhysicalRecord.ts';
import { toTrimmedString } from '@core/normalize.ts';
import type { TaskOperationEntry, TaskOperationsApi } from '@core/tasks/protocols.ts';
import type { ChatAttachment } from '@features/chat/ChatTypes.ts';

class ChatAttachmentTransfers {
    readonly #tasks: TaskOperationsApi;
    readonly #withdraw: (conversationId: string, clientId: string) => Promise<void>;
    readonly #conversationId: () => string | null;

    constructor(tasks: TaskOperationsApi, conversationId: () => string | null, withdraw: (conversationId: string, clientId: string) => Promise<void>) {
        this.#tasks = tasks;
        this.#withdraw = withdraw;
        this.#conversationId = conversationId;
    }

    project(attachments: readonly ChatAttachment[]): ChatAttachment[] {
        const conversationId = this.#conversationId();
        const merged = [...attachments];
        if (conversationId === null) return merged;
        for (const operation of this.#operations()) {
            const clientId = toTrimmedString(operation.meta?.['clientAttachmentId']);
            const filename = toTrimmedString(operation.meta?.['filename']);
            if (!clientId || !filename || merged.some((attachment) => (attachment.clientAttachmentId ?? attachment.id) === clientId)) continue;
            merged.push({ id: clientId, clientAttachmentId: clientId, conversationId, name: filename, file: null, size: 0, type: '', isImage: false, parseStatus: 'processing', draftSource: 'upload' });
        }
        return merged;
    }

    attachmentFromEvent(event: ConversationAttachmentChangedEvent, localAttachments: readonly ChatAttachment[]): ChatAttachment | null {
        const isComposerUpload = event.attachment.uploadOrigin === 'composer_picker' || event.attachment.uploadOrigin === 'composer_camera';
        if (!isComposerUpload || event.convId !== this.#conversationId() || event.attachment.state !== 'staged' || localAttachments.some((attachment) => attachment.id === event.attachment.clientAttachmentId)) return null;
        return chatAttachmentFromPhysicalPayload(event.convId, event.attachment);
    }

    #operations(): TaskOperationEntry[] {
        const conversationId = this.#conversationId();
        return conversationId === null ? [] : this.#tasks.getOperations({ conversationId }).filter((operation) => operation.meta?.['operation'] === 'conversation_attachment_upload');
    }

    subscribeChanges(listener: () => void): () => void {
        let signature: string | null = null;
        return this.#tasks.subscribeOperations({ types: ['background-job'] }, () => {
            const nextSignature = JSON.stringify([
                this.#conversationId(),
                this.#operations()
                    .map((operation) => operation.id)
                    .sort((firstId, secondId) => (firstId < secondId ? -1 : firstId > secondId ? 1 : 0))
            ]);
            if (nextSignature === signature) return;
            signature = nextSignature;
            listener();
        });
    }

    async remove(clientAttachmentId: string): Promise<void> {
        const conversationId = this.#conversationId();
        if (conversationId === null) return;
        const operation = this.#operations().find((candidate) => candidate.meta?.['clientAttachmentId'] === clientAttachmentId);
        if (operation === undefined) return;
        await this.#withdraw(conversationId, clientAttachmentId);
        await this.#tasks.cancelOperationById(operation.id);
    }
}

export { ChatAttachmentTransfers };
