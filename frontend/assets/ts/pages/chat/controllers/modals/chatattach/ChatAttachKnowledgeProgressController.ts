/* SoAI - Chat attach modal linked knowledge progress [frontend/assets/ts/pages/chat/controllers/modals/chatattach/ChatAttachKnowledgeProgressController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { createTaskOperationPanel, type TaskOperationPanel } from '@core/tasks/operationpanel/service.ts';
import type { RagIngestionStatus } from '@features/chat/public.ts';

const KNOWLEDGE_OPERATION_TYPES = ['rag-document-upload', 'rag-url-fetch', 'rag-folder-scan'];

class ChatAttachKnowledgeProgressController {
    readonly #container: HTMLElement;
    readonly #failure: HTMLElement;
    #panel: TaskOperationPanel | null = null;
    #conversationId: string | null = null;

    constructor(container: HTMLElement) {
        this.#container = container;
        this.#failure = container.ownerDocument.createElement('div');
        this.#failure.setAttribute('role', 'status');
        this.#failure.hidden = true;
    }

    sync(conversationId: string | null, status: RagIngestionStatus | null): void {
        if (conversationId !== this.#conversationId) {
            this.detach();
            if (conversationId !== null) {
                const panel = createTaskOperationPanel({
                    container: this.#container,
                    filter: { types: KNOWLEDGE_OPERATION_TYPES, conversationId }
                });
                this.#panel = panel;
                this.#conversationId = conversationId;
                panel.attach();
                this.#container.after(this.#failure);
            }
        }
        const failure = conversationId !== null && status?.conversationId === conversationId && status.state === 'failed' ? status.lastError || i18n.t('chat.ingestion.failed') : '';
        this.#failure.hidden = failure === '';
        if (this.#failure.textContent !== failure) this.#failure.textContent = failure;
    }

    detach(): void {
        this.#panel?.detach();
        this.#panel = null;
        this.#conversationId = null;
        this.#failure.hidden = true;
        this.#failure.textContent = '';
        this.#failure.remove();
    }
}

export { ChatAttachKnowledgeProgressController };
