/* SoAI - Chat multimedia content preview request mapper [frontend/assets/ts/features/chat/message/multimediaPreviewRequestMapper.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveHtmlPreviewHint } from '@core/richtextrenderer/htmlCodeSource.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { copySoaiPathLinkToClipboard, copySoaiPathTokenToClipboard } from '@core/fileexplorerbrowser/soaiPathClipboard.ts';
import { getLocation } from '@core/environment/public.ts';
import { isMediaProxyUrl } from '@core/api/endpoints/webuiPreviewPaths.ts';
import { basenameVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { downloadFileUrl } from '@core/api/fileUrlDownload.ts';
import type { SoaiPathOperationRequest, SoaiPathTokenResponse } from '@core/api/contracts/webuiChatOperationContracts.ts';
import { buildFileExplorerPreviewUrl } from '@core/api/endpoints/fileExplorerPaths.ts';
import { describeTextPreview, resolveChatPreviewHeaderDescription } from '@core/ui/modals/contentpreview/headerDescriptions.ts';
import { createMediaContentPreviewRequest, createTextContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import type { ContentPreviewConversationSoaiPathSourceReference, ContentPreviewImageMetadata, ContentPreviewOpenRequest } from '@core/ui/modals/contentpreview/types.ts';
import { requireSoaiPathTokenPath } from '@core/soailinks/codec.ts';
import type { NotificationType } from '@core/ui/notifications/notifications.ts';
import { copyChatMessageTextWithFeedback } from '@features/chat/message/messageCopyNotifications.ts';
import { createChatMultimediaPreviewMetadata, requireChatMultimediaPreviewUrl, type ChatMultimediaPreviewDataset } from '@features/chat/message/multimediaPreviewDataset.ts';
import { normalizeConversationVirtualPathValue } from '@features/chat/validation/soaiPathValues.ts';
import { parseSoaiPathToken } from '@features/chat/message/soaiPathContentPreviewPayload.ts';

type ChatMultimediaPreviewRequestHost = Readonly<{
    readonly owner: PresentationOwner;
    hasClipboardSupport: () => boolean;
    copyToClipboard: (text: string, options?: { notify?: (message: string, type: NotificationType) => void }) => Promise<void>;
    showNotification: (message: string, type: NotificationType) => void;
    requestConversationSoaiPathToken: (conversationId: string, payload: SoaiPathOperationRequest) => Promise<SoaiPathTokenResponse>;
}>;

type ChatMultimediaPreviewRequestMapping = Readonly<{
    request: ContentPreviewOpenRequest;
    beforeOpen: () => void;
}>;

type ChatMultimediaPreviewRequestMapperArguments = Readonly<{
    dataset: ChatMultimediaPreviewDataset;
    host: ChatMultimediaPreviewRequestHost;
    pauseInlineMedia: () => void;
}>;

const CHAT_MULTIMEDIA_DEFAULT_DOWNLOAD_NAMES = Object.freeze({
    image: 'soai-image.png',
    audio: 'soai-audio',
    video: 'soai-video'
});

const noopBeforeContentPreviewOpen = (): void => {};

const buildConversationSoaiPathOperationPayload = (sourceReference: ContentPreviewConversationSoaiPathSourceReference): SoaiPathOperationRequest => {
    const canonicalValue = normalizeConversationVirtualPathValue(sourceReference.value);
    if (canonicalValue === null) {
        throw new Error('SoAI path preview action requires a canonical conversation virtual path');
    }
    return {
        sourceReference: { type: 'conversation_virtual_path', value: canonicalValue },
        workspaceScope: { type: 'conversation_effective_workspace', rootFingerprint: sourceReference.rootFingerprint.trim() }
    };
};

const createMediaMetadata = (dataset: ChatMultimediaPreviewDataset): ContentPreviewImageMetadata => {
    const metadata = createChatMultimediaPreviewMetadata(dataset);
    return Object.freeze({
        contentType: metadata.contentType,
        contentLength: metadata.contentLength
    });
};

const requestConversationToken = async (sourceReference: ContentPreviewConversationSoaiPathSourceReference, host: ChatMultimediaPreviewRequestHost, signal?: AbortSignal): Promise<string> => {
    throwIfAborted(signal);
    const payload = await host.requestConversationSoaiPathToken(sourceReference.conversationId, buildConversationSoaiPathOperationPayload(sourceReference));
    throwIfAborted(signal);
    return parseSoaiPathToken(payload);
};

const createWorkspacePathResolver = (dataset: ChatMultimediaPreviewDataset, host: ChatMultimediaPreviewRequestHost): ((signal: AbortSignal) => Promise<string>) | null => {
    const sourceReference = dataset.sourceReference;
    if (sourceReference?.type === 'path') return async () => sourceReference.value;
    if (sourceReference?.type !== 'conversation_soai_path') return null;
    return async (signal) => requireSoaiPathTokenPath(await requestConversationToken(sourceReference, host, signal));
};

const createAttachHandler = (dataset: ChatMultimediaPreviewDataset, host: ChatMultimediaPreviewRequestHost): ((signal?: AbortSignal) => Promise<void>) | null => {
    const sourceReference = dataset.sourceReference;
    if (sourceReference?.type !== 'path') {
        if (sourceReference?.type !== 'conversation_soai_path') {
            return null;
        }
        return async (signal?: AbortSignal): Promise<void> => {
            await copySoaiPathTokenToClipboard(await requestConversationToken(sourceReference, host, signal), host);
        };
    }
    return async (): Promise<void> => {
        await copySoaiPathLinkToClipboard(sourceReference.value, host);
    };
};

const createTextCopyHandler = (host: ChatMultimediaPreviewRequestHost): ((text: string) => Promise<void>) => {
    return async (text: string): Promise<void> => {
        await copyChatMessageTextWithFeedback(
            {
                copyToClipboard: (value, options) => host.copyToClipboard(value, options),
                hasClipboardSupport: () => host.hasClipboardSupport(),
                showNotification: (message, type): void => host.showNotification(message, type)
            },
            text
        );
    };
};

const createMediaPreviewRequestMapping = (dataset: ChatMultimediaPreviewDataset, host: ChatMultimediaPreviewRequestHost, requestType: 'image' | 'audio' | 'video', pauseInlineMedia: () => void): ChatMultimediaPreviewRequestMapping => {
    const sourceUrl = requireChatMultimediaPreviewUrl(dataset, requestType);
    const downloadUrl = dataset.downloadUrl ?? sourceUrl;
    const downloadName = dataset.downloadName ?? CHAT_MULTIMEDIA_DEFAULT_DOWNLOAD_NAMES[requestType];
    const request = createMediaContentPreviewRequest({
        owner: host.owner,
        scope: 'chat',
        type: requestType,
        headerDescription: resolveChatPreviewHeaderDescription(requestType, dataset.contentType),
        title: dataset.title,
        sourceUrl,
        imageMetadata: createMediaMetadata(dataset),
        sourceReference: dataset.sourceReference,
        shareSource: dataset.shareSource ?? (dataset.sourceReference?.type === 'url' && dataset.downloadUrl ? { type: 'download', url: dataset.downloadUrl, filename: dataset.downloadName ?? dataset.title } : null),
        onRequestDownload: (signal) => downloadFileUrl(downloadUrl, { filename: downloadName, signal }),
        onRequestAttach: createAttachHandler(dataset, host),
        resolveWorkspacePath: createWorkspacePathResolver(dataset, host),
        openSourceUrl: dataset.openSourceUrl ?? sourceUrl
    });
    return Object.freeze({
        request,
        beforeOpen: requestType === 'audio' || requestType === 'video' ? pauseInlineMedia : noopBeforeContentPreviewOpen
    });
};

const createEmbedPreviewRequestMapping = (dataset: ChatMultimediaPreviewDataset, host: ChatMultimediaPreviewRequestHost): ChatMultimediaPreviewRequestMapping => {
    const sourceUrl = requireChatMultimediaPreviewUrl(dataset, 'embeds');
    return Object.freeze({
        request: createMediaContentPreviewRequest({
            owner: host.owner,
            scope: 'chat',
            type: 'embed',
            headerDescription: resolveChatPreviewHeaderDescription('embed', dataset.contentType),
            title: dataset.title,
            sourceUrl,
            imageMetadata: createMediaMetadata(dataset),
            sourceReference: dataset.sourceReference,
            shareSource: dataset.shareSource ?? null,
            onRequestDownload: null,
            onRequestAttach: createAttachHandler(dataset, host),
            openSourceUrl: dataset.openSourceUrl ?? sourceUrl
        }),
        beforeOpen: noopBeforeContentPreviewOpen
    });
};

const createTextDownloadHandler = (dataset: ChatMultimediaPreviewDataset): ((signal?: AbortSignal) => Promise<void>) | null => {
    const source = dataset.sourceReference;
    if (source?.type === 'path') return (signal) => downloadFileUrl(buildFileExplorerPreviewUrl(source.value, true), { filename: basenameVirtualPath(source.value), signal });
    if (source?.type !== 'url' || !dataset.downloadUrl) return null;
    const location = getLocation();
    const proxy = new URL(dataset.downloadUrl, location.href);
    if (proxy.origin !== location.origin || !isMediaProxyUrl(proxy) || new URLSearchParams(proxy.search).get('download') !== '1') return null;
    return (signal) => downloadFileUrl(proxy.href, { signal });
};

const createTextPreviewRequestMapping = (dataset: ChatMultimediaPreviewDataset, host: ChatMultimediaPreviewRequestHost): ChatMultimediaPreviewRequestMapping => {
    return Object.freeze({
        request: createTextContentPreviewRequest({
            owner: host.owner,
            scope: 'chat',
            type: 'text',
            htmlPreview: resolveHtmlPreviewHint(dataset.contentType, dataset.truncated),
            plaintext: dataset.truncated === true || Boolean(dataset.encoding && !dataset.encoding.startsWith('utf-')),
            headerDescription: dataset.encoding ? describeTextPreview(resolveChatPreviewHeaderDescription('text', dataset.contentType), dataset.encoding, dataset.truncated === true, false) : resolveChatPreviewHeaderDescription('text', dataset.contentType),
            baseline: { title: dataset.title, content: dataset.textContent ?? '', promptColor: null, sourceBytes: dataset.encoding ? (dataset.contentLength ?? undefined) : undefined },
            editable: false,
            languageMode: 'default',
            disableCopyWhenEmpty: false,
            disableDownloadWhenEmpty: false,
            colorToolkit: null,
            sourceReference: dataset.sourceReference,
            shareSource: dataset.shareSource ?? null,
            onRequestSave: null,
            onRequestDownload: createTextDownloadHandler(dataset),
            onRequestCopy: createTextCopyHandler(host),
            onRequestAttach: createAttachHandler(dataset, host),
            enhance: null,
            openSourceUrl: dataset.openSourceUrl,
            onStatePotentiallyChanged: null
        }),
        beforeOpen: noopBeforeContentPreviewOpen
    });
};

const mapChatMultimediaPreviewDatasetToContentPreviewRequest = ({ dataset, host, pauseInlineMedia }: ChatMultimediaPreviewRequestMapperArguments): ChatMultimediaPreviewRequestMapping => {
    if (dataset.type === 'image' || dataset.type === 'audio' || dataset.type === 'video') {
        return createMediaPreviewRequestMapping(dataset, host, dataset.type, pauseInlineMedia);
    }
    if (dataset.type === 'embed') {
        return createEmbedPreviewRequestMapping(dataset, host);
    }
    if (dataset.type === 'text') {
        return createTextPreviewRequestMapping(dataset, host);
    }
    const exhaustiveCheck: never = dataset.type;
    throw new Error(`Unhandled chat multimedia preview type: "${String(exhaustiveCheck)}"`);
};

export { mapChatMultimediaPreviewDatasetToContentPreviewRequest };
export type { ChatMultimediaPreviewRequestHost, ChatMultimediaPreviewRequestMapping };
