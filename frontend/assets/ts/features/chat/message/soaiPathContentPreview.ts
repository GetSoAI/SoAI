/* SoAI - Chat SoAI path content preview [frontend/assets/ts/features/chat/message/soaiPathContentPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { describeTextPreview } from '@core/ui/modals/contentpreview/headerDescriptions.ts';
import { classifyFileBrowserMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import { resolveHtmlPreviewHint } from '@core/richtextrenderer/htmlCodeSource.ts';
import type { LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { buildWebuiConversationAbsolutePathsResolvePath, buildWebuiConversationSoaiPathContentPath } from '@core/api/endpoints/webuiConversationPaths.ts';
import { fetchJson } from '@core/api/jsonRequestGate.ts';
import { requireJsonResponsePayload } from '@core/api/jsonResponsePayload.ts';
import { isAbsoluteFilesystemPath, resolveAbsoluteFilesystemPath } from '@core/filePathResolution.ts';
import { buildSoaiPathToken, requireSoaiPathTokenPath } from '@core/soailinks/codec.ts';
import { downloadAuthenticatedResponse } from '@core/api/authenticatedDownload.ts';
import { createAbortError, isAbortError, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { buildFileExplorerDeepLink, fileExplorerRevealTarget } from '@core/fileexplorerbrowser/deepLinks.ts';
import { copySoaiPathTokenToClipboard } from '@core/fileexplorerbrowser/soaiPathClipboard.ts';
import { i18n } from '@core/i18n/index.ts';
import { createDocumentOrPdfContentPreviewRequest } from '@core/ui/modals/contentpreview/pdfPreview.ts';
import { createMediaContentPreviewRequest, createTextContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import { requireContentPreviewModalService } from '@core/ui/modals/contentpreview/service.ts';
import type { ContentPreviewOpenRequest } from '@core/ui/modals/contentpreview/types.ts';
import type { ChatPageApi, ChatSoaiPathsApi } from '@features/chat/pagecontracts/types.ts';
import type { SoaiPathStoragePart } from '@features/chat/attachments/soaiPathContentPart.ts';
import { copyChatMessageTextWithFeedback, type ChatMessageCopyFeedbackDependencies, type CopyActionDependencies } from '@features/chat/message/messageCopyNotifications.ts';
import { requireMatchingResolveRecords } from '@features/chat/attachments/soaiLinkResolveValidation.ts';
import { resolveSoaiPathDraftRecordTitle, type SoaiPathDraftRecord } from '@features/chat/attachments/soaiPathDraftRecords.ts';
import { reportInlinePreviewRequestFailure } from '@features/chat/message/enhancers/inlineMultimediaRequestFailure.ts';
import { parseAbsolutePathsResolveResult, resolveAbsolutePathsResultPreviewFailure, type AbsolutePathsResolveResultOk } from '@features/chat/message/enhancers/inlineMultimediaAbsolutePathResolvePayload.ts';
import { SoaiPathPreviewError, buildSourceReference, parseFolderEntriesText, parseOpenVirtualPath, parseSoaiPathToken, requireSoaiPathContentPart, resolveContentLength, resolveContentType, resolvePreviewType } from '@features/chat/message/soaiPathContentPreviewPayload.ts';

type ChatSoaiPathContentPreviewDependencies = CopyActionDependencies & {
    readonly owner: PresentationOwner;
    soaiPathsApi: Pick<ChatSoaiPathsApi, 'preview' | 'read' | 'download' | 'open' | 'token'>;
};

type PreviewOrigin = {
    conversationId: string;
    isCurrent: () => boolean;
    shouldOpen?: () => boolean;
};

type ChatSoaiPathContentPreviewOpenArguments = PreviewOrigin & {
    title: string;
    contentPart: SoaiPathStoragePart;
    headerDescription?: string;
    onRequestAttach?: () => Promise<void>;
};

const isUnavailableDownloadResponse = (response: Response): boolean => {
    const contentType = response.headers.get('content-type')?.toLowerCase() ?? '';
    return !response.ok || contentType.includes('application/json');
};

class ChatSoaiPathContentPreview {
    readonly #owner: PresentationOwner;
    readonly #soaiPathsApi: Pick<ChatSoaiPathsApi, 'preview' | 'read' | 'download' | 'open' | 'token'>;
    readonly #runWithBoundary: CopyActionDependencies['runWithBoundary'];
    readonly #copyFeedback: ChatMessageCopyFeedbackDependencies;
    #run: LifecycleRun | null = null;

    constructor(dependencies: ChatSoaiPathContentPreviewDependencies) {
        this.#owner = dependencies.owner;
        this.#soaiPathsApi = dependencies.soaiPathsApi;
        this.#runWithBoundary = dependencies.runWithBoundary;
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

    open(inputArguments: ChatSoaiPathContentPreviewOpenArguments): void {
        this.#start(inputArguments, (run) => this.#runOpen(inputArguments, run));
    }

    openFile(origin: PreviewOrigin & { path: string; attach: (record: SoaiPathDraftRecord) => void }, api: ChatPageApi): void {
        this.#start(origin, async (run) => {
            const entry = await this.#resolveToolPath(origin, api, run);
            if (entry.type === 'folder') throw new SoaiPathPreviewError(i18n.t('chat.inlinePreviews.unavailableMessage'), 'invalid_reference');
            const conversationId = origin.conversationId;
            const signal = run.signal;
            const chat = api.webui.chat;

            const token = buildSoaiPathToken({ virtualPath: entry.virtualPath });
            const response = await chat.soaiLinks.resolve(conversationId, { rawText: token }, { signal });
            const [record] = requireMatchingResolveRecords(response, token);
            if (record === undefined || record.contentPart.entryType !== 'file') throw new SoaiPathPreviewError(i18n.t('chat.inlinePreviews.unavailableMessage'), 'invalid_reference');
            await this.#runOpen(
                {
                    ...origin,
                    title: resolveSoaiPathDraftRecordTitle(record),
                    contentPart: record.contentPart,
                    onRequestAttach: async () => {
                        origin.attach(record);
                    }
                },
                run
            );
        });
    }

    openFolder(origin: PreviewOrigin & { path: string; openFolder: (virtualPath: string, isCurrent: () => boolean) => Promise<void> }, api: ChatPageApi): void {
        this.#start(origin, async (run) => {
            const entry = await this.#resolveToolPath(origin, api, run);
            if (entry.type !== 'folder') throw new SoaiPathPreviewError(i18n.t('chat.inlinePreviews.unavailableMessage'), 'invalid_reference');
            if (this.#canOpen(origin, run)) await origin.openFolder(entry.virtualPath, () => this.#canOpen(origin, run));
        });
    }

    async #resolveToolPath(origin: PreviewOrigin & { path: string }, api: ChatPageApi, run: LifecycleRun): Promise<AbsolutePathsResolveResultOk> {
        const signal = run.signal;
        let path = origin.path;
        if (!isAbsoluteFilesystemPath(path)) {
            const workspace = await api.webui.chat.workspacePath.getConfig(origin.conversationId, { signal });
            if (!this.#isCurrent(origin, run)) throw createAbortError('Preview origin changed');
            if (workspace.effectiveWorkspacePath === null) throw new SoaiPathPreviewError(i18n.t('chat.inlinePreviews.unavailableMessage'), 'invalid_reference');
            path = resolveAbsoluteFilesystemPath(workspace.effectiveWorkspacePath, path);
        }
        const payload = await fetchJson(api, buildWebuiConversationAbsolutePathsResolvePath(origin.conversationId), { method: 'POST', body: { paths: [path] }, signal });
        if (!this.#isCurrent(origin, run)) throw createAbortError('Preview origin changed');
        const entry = parseAbsolutePathsResolveResult(requireJsonResponsePayload(payload, 'Chat tool path')).find((candidate) => candidate.path === path);
        if (entry?.status !== 'ok') {
            const failure = resolveAbsolutePathsResultPreviewFailure(entry ?? null);
            throw new SoaiPathPreviewError(failure.message, failure.reasonCode);
        }
        return entry;
    }

    #start(origin: PreviewOrigin, open: (run: LifecycleRun) => Promise<void>): void {
        const service = requireContentPreviewModalService();
        const run = service.beginOpen(this.#owner);
        if (!run) return;
        this.reset();
        this.#run = run;
        terminateHandledPromise(
            this.#runWithBoundary('chat:soaiPathContentPreviewOpen', async () => {
                if (!this.#canOpen(origin, run)) return;
                try {
                    await open(run);
                } catch (error) {
                    if (isAbortError(error) || !this.#canOpen(origin, run)) return;
                    const failure = ensureError(error);
                    if (failure instanceof SoaiPathPreviewError) {
                        const message = failure.reasonCode === 'not_found' ? i18n.t('chat.inlinePreviews.notFoundMessage') : failure.reasonCode === 'access_denied' ? i18n.t('chat.inlinePreviews.accessDeniedMessage') : failure.reasonCode === 'invalid_reference' ? i18n.t('chat.inlinePreviews.invalidReferenceMessage') : i18n.t('chat.inlinePreviews.unavailableMessage');
                        this.#copyFeedback.showNotification(message, 'warning');
                        return;
                    }
                    reportInlinePreviewRequestFailure(failure, this.#copyFeedback.showNotification);
                    throw failure;
                } finally {
                    service.finishOpen(run);
                }
            })
        );
    }

    async #runOpen(inputArguments: ChatSoaiPathContentPreviewOpenArguments, run: LifecycleRun): Promise<void> {
        if (!this.#canOpen(inputArguments, run)) return;
        const contentPart = requireSoaiPathContentPart(inputArguments.contentPart);
        const opened = await this.#resolveOpenSourceUrl(inputArguments.conversationId, contentPart, run.signal);
        if (!this.#canOpen(inputArguments, run)) return;
        const request = await this.#buildRequest(inputArguments, contentPart, opened.url, run, opened.mimeType);
        if (this.#canOpen(inputArguments, run)) requireContentPreviewModalService().open(request, run);
    }

    #canOpen(origin: PreviewOrigin, run: LifecycleRun): boolean {
        return this.#isCurrent(origin, run) && origin.shouldOpen?.() !== false;
    }

    async #resolveOpenSourceUrl(conversationId: string, contentPart: SoaiPathStoragePart, signal: AbortSignal): Promise<{ url: string | null; mimeType: string | null }> {
        const payload = await this.#runWithBoundary('chat:soaiPathContentPreviewOpenSource', () => this.#soaiPathsApi.open(conversationId, { contentPart: contentPart }, { signal }));
        if (payload.state !== 'available') throw new SoaiPathPreviewError(i18n.t('chat.inlinePreviews.unavailableMessage'), 'not_found');
        const virtualPath = parseOpenVirtualPath(payload);
        return { mimeType: payload.mimeType ?? null, url: virtualPath === null ? null : buildFileExplorerDeepLink(fileExplorerRevealTarget(virtualPath)) };
    }

    async #buildRequest(inputArguments: ChatSoaiPathContentPreviewOpenArguments, contentPart: SoaiPathStoragePart, openSourceUrl: string | null, run: LifecycleRun, mimeType: string | null): Promise<ContentPreviewOpenRequest> {
        const sourceReference = buildSourceReference(inputArguments.conversationId, contentPart);
        const previewType = mimeType ? classifyFileBrowserMimeType(mimeType) : resolvePreviewType(contentPart);
        const headerDescription = inputArguments.headerDescription ?? i18n.t('chat.attachments.badge.soaiLink');
        const onRequestAttach = async (): Promise<void> => {
            if (!this.#isCurrent(inputArguments, run) || inputArguments.shouldOpen?.() === false) {
                throw createAbortError('Operation aborted');
            }
            if (inputArguments.onRequestAttach !== undefined) {
                await inputArguments.onRequestAttach();
            } else {
                await copySoaiPathTokenToClipboard(await this.#requestToken(inputArguments, contentPart, run, run.signal));
            }
        };
        const onRequestDownload = contentPart.entryType === 'folder' ? null : (signal?: AbortSignal) => runWithAbortSignalScope([signal, run.signal], (activeSignal) => this.#download(inputArguments, contentPart, run, activeSignal));
        if (previewType === 'text' || contentPart.entryType === 'folder') {
            const text = contentPart.entryType === 'folder' ? null : await this.#readTextPreview(inputArguments.conversationId, contentPart, run.signal);
            const content = text?.text ?? (await this.#readFolderPreview(inputArguments.conversationId, contentPart, run.signal));
            const truncated = text?.truncated ?? (previewType === 'text' && (resolveContentLength(contentPart) ?? 0) > 262_144);
            return createTextContentPreviewRequest({
                owner: this.#owner,
                scope: 'chat',
                htmlPreview: resolveHtmlPreviewHint(mimeType ?? resolveContentType(contentPart), truncated),
                headerDescription: text?.encoding ? describeTextPreview(headerDescription, text.encoding, truncated, false) : truncated ? i18n.t('chat.attachments.textPreviewTruncated') : headerDescription,
                plaintext: truncated || Boolean(text && !text.encoding?.startsWith('utf-')),
                sourceReference,
                openSourceUrl,
                externalOpenBehavior: 'neverConfirm',
                type: 'text',
                baseline: { title: inputArguments.title, content, promptColor: null, sourceBytes: contentPart.sizeBytes ?? undefined },
                editable: false,
                languageMode: 'default',
                disableCopyWhenEmpty: true,
                disableDownloadWhenEmpty: false,
                colorToolkit: null,
                onRequestSave: null,
                onRequestDownload,
                onRequestCopy: async (text) => await copyChatMessageTextWithFeedback(this.#copyFeedback, text),
                onRequestAttach,
                enhance: null,
                onStatePotentiallyChanged: null
            });
        }
        if (previewType === 'image' || previewType === 'audio' || previewType === 'video') {
            const sourceUrl = buildWebuiConversationSoaiPathContentPath(inputArguments.conversationId, contentPart, false);
            return createMediaContentPreviewRequest({
                owner: this.#owner,
                scope: 'chat',
                headerDescription,
                sourceReference,
                openSourceUrl,
                externalOpenBehavior: 'neverConfirm',
                type: previewType,
                title: inputArguments.title,
                sourceUrl,
                imageMetadata: { contentType: mimeType ?? resolveContentType(contentPart), contentLength: resolveContentLength(contentPart) },
                onRequestDownload,
                onRequestAttach,
                resolveWorkspacePath: async (signal) => requireSoaiPathTokenPath(await this.#requestToken(inputArguments, contentPart, run, signal))
            });
        }
        const type = previewType === 'document' ? 'document' : 'file';
        return createDocumentOrPdfContentPreviewRequest({
            mimeType,
            contentLength: resolveContentLength(contentPart),
            pdfSourceUrl: buildWebuiConversationSoaiPathContentPath(inputArguments.conversationId, contentPart, false),
            owner: this.#owner,
            scope: 'chat',
            headerDescription,
            sourceReference,
            openSourceUrl,
            externalOpenBehavior: 'neverConfirm',
            type,
            title: inputArguments.title,
            onRequestDownload,
            onRequestAttach
        });
    }

    async #readTextPreview(conversationId: string, contentPart: SoaiPathStoragePart, signal: AbortSignal): Promise<{ text: string; encoding?: string; truncated?: boolean }> {
        const read = (confirmed: boolean) => this.#runWithBoundary('chat:soaiPathContentPreviewRead', () => this.#soaiPathsApi.read(conversationId, { contentPart }, { signal, ...(confirmed ? { query: { encoding: 'windows-1252' } } : {}) }));
        let payload = await read(false);
        if (!signal.aborted && payload.state === 'unavailable' && payload.ambiguous) {
            if (!(await requireDialogsService().showConfirmation({ owner: this.#owner, signal, message: i18n.t('fileExplorer.errors.ambiguousEncoding') })) || signal.aborted) throw createAbortError();
            payload = await read(true);
        }
        if (payload.state !== 'available') {
            throw new Error('SoAI path text preview is unavailable');
        }
        return payload;
    }

    async #readFolderPreview(conversationId: string, contentPart: SoaiPathStoragePart, signal: AbortSignal): Promise<string> {
        const payload = await this.#runWithBoundary('chat:soaiPathContentPreviewFolder', () => this.#soaiPathsApi.preview(conversationId, { contentPart: contentPart }, { signal }));
        return parseFolderEntriesText(payload);
    }

    async #download(inputArguments: ChatSoaiPathContentPreviewOpenArguments, contentPart: SoaiPathStoragePart, run: LifecycleRun, signal: AbortSignal): Promise<void> {
        if (!this.#isCurrent(inputArguments, run)) {
            throw createAbortError('Operation aborted');
        }
        const response = await this.#runWithBoundary('chat:soaiPathContentPreviewDownload', () => this.#soaiPathsApi.download(inputArguments.conversationId, { contentPart: contentPart }, { rawResponse: true, signal }));
        if (!(typeof Response === 'function' && response instanceof Response)) {
            throw new Error('SoAI path download did not return a Response');
        }
        if (isUnavailableDownloadResponse(response)) {
            throw new Error('SoAI path download is unavailable');
        }
        if (!this.#isCurrent(inputArguments, run)) {
            throw createAbortError('Operation aborted');
        }
        await downloadAuthenticatedResponse(response, { filename: inputArguments.title, signal });
    }

    async #requestToken(inputArguments: ChatSoaiPathContentPreviewOpenArguments, contentPart: SoaiPathStoragePart, run: LifecycleRun, signal: AbortSignal): Promise<string> {
        if (!this.#isCurrent(inputArguments, run)) {
            throw createAbortError('Operation aborted');
        }
        const payload = await this.#runWithBoundary('chat:soaiPathContentPreviewToken', () => this.#soaiPathsApi.token(inputArguments.conversationId, { contentPart: contentPart }, { signal }));
        if (!this.#isCurrent(inputArguments, run)) {
            throw createAbortError('Operation aborted');
        }
        throwIfAborted(signal);
        return parseSoaiPathToken(payload);
    }

    #isCurrent(inputArguments: PreviewOrigin, run: LifecycleRun): boolean {
        return this.#run === run && !run.signal.aborted && inputArguments.isCurrent();
    }
}

export { ChatSoaiPathContentPreview };
export type { ChatSoaiPathContentPreviewOpenArguments };
