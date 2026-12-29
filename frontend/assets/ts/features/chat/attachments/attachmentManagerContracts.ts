/* SoAI - Chat attachment manager constructor contracts [frontend/assets/ts/features/chat/attachments/attachmentManagerContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { AttachmentAcquisitionScope } from '@core/attachments/protocols.ts';
import type { ConversationAttachmentChangedEvent, PhysicalAttachmentPayload } from '@core/realtime/eventcontracts/attachmentContracts.ts';
import type { ModuleLogger } from '@core/moduleContext.ts';
import type { ChatAttachment, ChatAttachmentUIManager } from '@features/chat/ChatTypes.ts';
import type { ChatAttachmentFailureReporter, LoadAttachmentDraft, LoadPhysicalAttachmentStatus } from '@features/chat/attachments/attachmentPhysicalLifecycle.ts';
import type { SoaiPathImagePreviewLoader } from '@features/chat/attachments/soaiPathImagePreviewLifecycle.ts';

interface ChatAttachmentIntake {
    transferPrivateFiles?(files: File[]): Promise<void>;
    readonly scope: AttachmentAcquisitionScope;
    acceptConversation(): Promise<string | null>;
}

interface ChatAttachmentProcessorContract {
    abortAttachment(attachmentId: string): void;
    waitForAttachments(attachments: readonly ChatAttachment[]): Promise<void>;
    processAttachment(attachment: ChatAttachment, conversationId: string): Promise<PhysicalAttachmentPayload | null>;
}

interface ChatAttachmentManagerOptions {
    transfers?: import('@features/chat/attachments/ChatAttachmentTransfers.ts').ChatAttachmentTransfers;
    captureIntake(): ChatAttachmentIntake;
    attachmentProcessor: ChatAttachmentProcessorContract;
    uiManager: ChatAttachmentUIManager;
    logger: ModuleLogger;
    errorHandler: ChatAttachmentFailureReporter;
    withdrawPhysicalUpload?: ((conversationId: string, clientAttachmentId: string) => Promise<void>) | null;
    subscribeAttachmentChanged?: ((listener: (event: ConversationAttachmentChangedEvent) => void) => () => void) | null;
    loadAttachmentDraft?: LoadAttachmentDraft;
    loadPhysicalAttachmentStatus?: LoadPhysicalAttachmentStatus;
    subscribeConnected?: (listener: () => void) => () => void;
    loadSoaiPathImagePreview?: SoaiPathImagePreviewLoader | null;
}

export type { ChatAttachmentIntake, ChatAttachmentManagerOptions, ChatAttachmentProcessorContract };
