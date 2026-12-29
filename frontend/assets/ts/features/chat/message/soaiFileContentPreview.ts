/* SoAI - Chat SoAI file content preview [frontend/assets/ts/features/chat/message/soaiFileContentPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveHtmlPreviewHint } from '@core/richtextrenderer/htmlCodeSource.ts';
import { classifyFileBrowserMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import type { LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';
import type { ContentPreviewShareSource } from '@core/ui/modals/contentpreview/types.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { decodeAttachmentPreview } from '@core/api/contracts/fileExplorerContracts.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { APIError } from '@core/apiError.ts';
import { i18n } from '@core/i18n/index.ts';
import { downloadFileUrl } from '@core/api/fileUrlDownload.ts';
import { describeTextPreview, resolveChatPreviewHeaderDescription } from '@core/ui/modals/contentpreview/headerDescriptions.ts';
import { buildWebuiConversationAttachmentContentPath } from '@core/api/endpoints/webuiConversationPaths.ts';
import { createDocumentOrPdfContentPreviewRequest } from '@core/ui/modals/contentpreview/pdfPreview.ts';
import { createMediaContentPreviewRequest, createTextContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import { requireContentPreviewModalService } from '@core/ui/modals/contentpreview/service.ts';
import type { SoaiFilePreviewType } from '@features/chat/attachments/attachmentPreviewTypes.ts';
import { copyChatMessageTextWithFeedback, type ChatMessageCopyFeedbackDependencies, type CopyActionDependencies } from '@features/chat/message/messageCopyNotifications.ts';

type ChatSoaiFileContentPreviewDependencies = CopyActionDependencies & {
    readonly owner: PresentationOwner;
    fetchPreview: (url: string, signal: AbortSignal, windows1252: boolean) => Promise<ReturnType<typeof decodeAttachmentPreview>>;
};

type ChatSoaiFileContentPreviewOpenArguments = {
    shareSource?: ContentPreviewShareSource | null;
    title: string;
    previewType: SoaiFilePreviewType;
    previewUrl: string;
    downloadUrl: string;
    contentType: string | null;
    contentLength: number | null;
    isCurrent: () => boolean;
};

class ChatSoaiFileContentPreview {
    readonly #owner: PresentationOwner;
    readonly #runWithBoundary: CopyActionDependencies['runWithBoundary'];
    readonly #fetchPreview: (url: string, signal: AbortSignal, windows1252: boolean) => Promise<ReturnType<typeof decodeAttachmentPreview>>;
    readonly #copyFeedback: ChatMessageCopyFeedbackDependencies;
    #run: LifecycleRun | null = null;

    constructor(dependencies: ChatSoaiFileContentPreviewDependencies) {
        this.#owner = dependencies.owner;
        this.#runWithBoundary = dependencies.runWithBoundary;
        this.#fetchPreview = dependencies.fetchPreview;
        this.#copyFeedback = {
            hasClipboardSupport: dependencies.hasClipboardSupport,
            copyToClipboard: dependencies.copyToClipboard,
            showNotification: dependencies.showNotification
        };
    }

    reset(): void {
        this.#run?.controller.abort();
        this.#run = null;
    }

    open(inputArguments: ChatSoaiFileContentPreviewOpenArguments): void {
        const service = requireContentPreviewModalService();
        const run = service.beginOpen(this.#owner);
        if (!run) return;
        this.reset();
        this.#run = run;
        terminateHandledPromise(this.#runWithBoundary('chat:soaiFileContentPreviewOpen', () => this.#runOpen(inputArguments, run)));
    }

    async #runOpen(request: ChatSoaiFileContentPreviewOpenArguments, run: LifecycleRun): Promise<void> {
        try {
            let preview = await this.#fetchPreview(request.previewUrl, run.signal, false);
            if (!this.#isCurrent(request, run)) return;
            if (preview.ambiguous && (await requireDialogsService().showConfirmation({ owner: this.#owner, signal: run.signal, message: i18n.t('fileExplorer.errors.ambiguousEncoding') }))) {
                if (!this.#isCurrent(request, run)) return;
                preview = await this.#fetchPreview(request.previewUrl, run.signal, true);
            }
            if (!this.#isCurrent(request, run)) return;
            const type = classifyFileBrowserMimeType(preview.mimeType);
            const inputArguments: ChatSoaiFileContentPreviewOpenArguments = { ...request, contentType: preview.mimeType, contentLength: preview.sizeBytes, previewType: type === 'text' && !preview.text ? 'file' : type };
            if (preview.text) {
                this.#openText(inputArguments, run, preview.text);
                return;
            }
            if (inputArguments.previewType === 'image' || inputArguments.previewType === 'audio' || inputArguments.previewType === 'video') {
                requireContentPreviewModalService().open(
                    createMediaContentPreviewRequest({
                        owner: this.#owner,
                        scope: 'chat',
                        type: inputArguments.previewType,
                        headerDescription: resolveChatPreviewHeaderDescription(inputArguments.previewType, inputArguments.contentType),
                        title: inputArguments.title,
                        sourceUrl: inputArguments.previewUrl,
                        imageMetadata: { contentType: inputArguments.contentType, contentLength: inputArguments.contentLength },
                        sourceReference: null,
                        shareSource: inputArguments.shareSource ?? null,
                        onRequestDownload: (signal) => downloadFileUrl(inputArguments.downloadUrl, { filename: inputArguments.title, signal }),
                        onRequestAttach: null,
                        openSourceUrl: inputArguments.downloadUrl
                    }),
                    run
                );
                return;
            }
            requireContentPreviewModalService().open(
                createDocumentOrPdfContentPreviewRequest({
                    mimeType: preview.mimeType,
                    contentLength: preview.sizeBytes,
                    pdfSourceUrl: request.shareSource?.type === 'attachment' ? buildWebuiConversationAttachmentContentPath(request.shareSource.conversationId, request.shareSource.attachmentId, false) : null,
                    owner: this.#owner,
                    scope: 'chat',
                    type: inputArguments.previewType === 'document' ? 'document' : 'file',
                    headerDescription: resolveChatPreviewHeaderDescription(inputArguments.previewType, inputArguments.contentType),
                    title: inputArguments.title,
                    sourceReference: null,
                    shareSource: inputArguments.shareSource ?? null,
                    onRequestDownload: (signal) => downloadFileUrl(inputArguments.downloadUrl, { filename: inputArguments.title, signal }),
                    onRequestAttach: null,
                    openSourceUrl: inputArguments.downloadUrl
                }),
                run
            );
        } catch (error) {
            const normalizedError = ensureError(error);
            if (isAbortError(normalizedError) || !this.#isCurrent(request, run)) {
                return;
            }
            if (normalizedError instanceof APIError && normalizedError.status === 404) {
                this.#copyFeedback.showNotification(i18n.t('chat.attachments.unavailableReupload'), 'warning');
                return;
            }
            throw normalizedError;
        } finally {
            requireContentPreviewModalService().finishOpen(run);
        }
    }

    #openText(inputArguments: ChatSoaiFileContentPreviewOpenArguments, run: LifecycleRun, { content, truncated, encoding }: NonNullable<ReturnType<typeof decodeAttachmentPreview>['text']>): void {
        requireContentPreviewModalService().open(
            createTextContentPreviewRequest({
                owner: this.#owner,
                scope: 'chat',
                type: 'text',
                htmlPreview: resolveHtmlPreviewHint(inputArguments.contentType, truncated),
                headerDescription: describeTextPreview(resolveChatPreviewHeaderDescription('text', inputArguments.contentType), encoding, truncated, false),
                plaintext: truncated || !encoding.startsWith('utf-'),
                baseline: { title: inputArguments.title, content, promptColor: null, sourceBytes: inputArguments.contentLength ?? undefined },
                editable: false,
                languageMode: 'default',
                disableCopyWhenEmpty: true,
                disableDownloadWhenEmpty: false,
                colorToolkit: null,
                sourceReference: null,
                shareSource: inputArguments.shareSource ?? null,
                onRequestSave: null,
                onRequestDownload: (signal) => downloadFileUrl(inputArguments.downloadUrl, { filename: inputArguments.title, signal }),
                onRequestCopy: async (text) => await copyChatMessageTextWithFeedback(this.#copyFeedback, text),
                onRequestAttach: null,
                enhance: null,
                openSourceUrl: inputArguments.downloadUrl,
                externalOpenBehavior: 'neverConfirm',
                onStatePotentiallyChanged: null
            }),
            run
        );
    }

    #isCurrent(inputArguments: Pick<ChatSoaiFileContentPreviewOpenArguments, 'isCurrent'>, run: LifecycleRun): boolean {
        return this.#run === run && !run.signal.aborted && inputArguments.isCurrent();
    }
}

export { ChatSoaiFileContentPreview };
export type { ChatSoaiFileContentPreviewOpenArguments };
