/* SoAI - Chat feature message render model [frontend/assets/ts/features/chat/message/messageRenderModel.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PeopleMessage, PeopleThread } from '@core/api/contracts/peopleChat.ts';
import type { ChatMessage } from '@features/chat/ChatTypes.ts';
import type { ChatComparisonTurnRenderModel } from '@features/chat/comparisonTurnRenderModel.ts';
import type { ChatMessageRenderPresentation } from '@features/chat/message/messageRenderPresentation.ts';

type ChatMessageRenderModel = {
    message: ChatMessage;
    conversationId: string;
    index: number;
    comparisonTurn: ChatComparisonTurnRenderModel | null;
    presentation: ChatMessageRenderPresentation;
    forceSettledAssistantActions?: boolean;
    forceSettledAssistantBody?: boolean;
};

type PeopleMessageRenderModel = { deletionState: import('@features/chat/message/messageDeleteUndoPendingRegistry.ts').MessageDeletionState; message: PeopleMessage; thread: PeopleThread; viewer: { id: number; username: string }; avatar: string | null };
export type { ChatMessageRenderModel, PeopleMessageRenderModel };
