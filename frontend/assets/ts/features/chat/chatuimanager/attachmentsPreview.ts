/* SoAI - Chat feature attachments preview [frontend/assets/ts/features/chat/chatuimanager/attachmentsPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { buildWebuiConversationAttachmentContentPath } from '@core/api/endpoints/webuiConversationPaths.ts';
import { serializeSoaiPathContentPart } from '@core/api/contracts/webuiSoaiPathSerialization.ts';
import { isArray, isNonNegativeInteger, isString } from '@core/typeGuards.ts';
import { i18n } from '@core/i18n/index.ts';
import { syncSpeechAttachmentGuidance } from '@features/chat/chatuimanager/speechAttachmentGuidance.ts';
import { toTrimmedStringOrNull } from '@core/normalize.ts';
import { classifyFileBrowserMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import { stableJsonStringify } from '@core/serialization/json.ts';
import { EMPTY_UI_HTML, uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { CHAT_ICON_SIZE_SM } from '@features/chat/chatConstants.ts';
import { resolvePhysicalAttachmentPreviewUrl } from '@features/chat/attachments/physicalAttachmentPreviewUrl.ts';
import { resolveDraftAttachmentIconName, resolveDraftAttachmentStatusLabel } from '@features/chat/attachments/draftAttachmentPresentation.ts';
import { appendPhysicalAttachmentProviderStatus } from '@features/chat/attachments/physicalAttachmentProviderStatus.ts';
import { updateDraftPreview } from '@features/chat/chatuimanager/draftPreview.ts';
import { renderKnowledgeRows } from '@features/chat/chatuimanager/attachmentPreviewKnowledgeRows.ts';
import { getElement } from '@features/chat/chatuimanager/dom.ts';
import { buildChatFilePreviewItemDocumentMarkup, renderDraftFileRemoval } from '@features/chat/chatuimanager/filePreviewItemDocumentMarkup.ts';
import { isSoaiPathDraftRecord, requireSoaiPathDraftRecordVirtualPath, resolveSoaiPathDraftRecordMediaMetadata, resolveSoaiPathDraftRecordRootFingerprint } from '@features/chat/attachments/soaiPathDraftRecords.ts';
import { knowledgeSummaryMatchesIngestion } from '@features/chat/knowledgeAttachmentPresentation.ts';
import type { InlineMediaOpenAction } from '@features/chat/message/enhancers/inlineMultimediaCardTypes.ts';
import { renderChatMultimediaPreviewActionAttributes, resolveChatMultimediaPreviewSourceReferenceForUrl } from '@features/chat/message/multimediaPreviewDataset.ts';
import type { ChatAttachment } from '@features/chat/ChatTypes.ts';
import type { ChatUIManagerContext, DraftPreviewEntry } from '@features/chat/chatuimanager/types.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';

const resolvePhysicalAttachmentMediaMetadata = (attachment: ChatAttachment): { contentType: string | null; contentLength: number | null } => {
    return {
        contentType: toTrimmedStringOrNull(attachment.mimeType),
        contentLength: isNonNegativeInteger(attachment.sizeBytes) ? attachment.sizeBytes : null
    };
};

const resolveImageAttachmentOpenAction = (context: ChatUIManagerContext, attachment: ChatAttachment, previewUrl: string): InlineMediaOpenAction => {
    const soaiPathRecord = attachment.soaiPathRecord;
    if (isSoaiPathDraftRecord(soaiPathRecord)) {
        const virtualPath = requireSoaiPathDraftRecordVirtualPath(soaiPathRecord);
        const conversationId = context.dependencies.session.getCurrentConversationId();
        const rootFingerprint = resolveSoaiPathDraftRecordRootFingerprint(soaiPathRecord);
        const metadata = resolveSoaiPathDraftRecordMediaMetadata(soaiPathRecord);
        return {
            type: 'image',
            previewUrl,
            openSourceUrl: previewUrl,
            title: attachment.name,
            downloadName: attachment.name,
            downloadUrl: null,
            contentType: metadata.contentType,
            contentLength: metadata.contentLength,
            sourceReference: conversationId === null || rootFingerprint === null ? null : { type: 'conversation_soai_path', conversationId, rootFingerprint, value: virtualPath },
            requireMetadata: false
        };
    }
    const metadata = resolvePhysicalAttachmentMediaMetadata(attachment);
    return {
        type: 'image',
        previewUrl,
        openSourceUrl: previewUrl,
        title: attachment.name,
        downloadName: attachment.name,
        downloadUrl: toTrimmedStringOrNull(attachment.downloadUrl),
        contentType: metadata.contentType,
        contentLength: metadata.contentLength,
        sourceReference: resolveChatMultimediaPreviewSourceReferenceForUrl(previewUrl),
        requireMetadata: false
    };
};

const renderLeadingIcon = (context: ChatUIManagerContext, iconName: IconName): TrustedHtml => uiHtml`<span class="file-preview-leading-icon" aria-hidden="true">${context.dependencies.getCachedIcon(iconName, { size: 16, strokeWidth: 1.5 })}</span>`;

const resolveDraftAttachmentOpenAttributes = (context: ChatUIManagerContext, attachment: ChatAttachment, imageActionAttributes: TrustedHtml): TrustedHtml | undefined => {
    const record = attachment.soaiPathRecord;
    if (isSoaiPathDraftRecord(record)) {
        const serializedContentPart = stableJsonStringify(serializeSoaiPathContentPart(record.contentPart));
        return uiHtml` data-action="${uiAttr(CHAT_ACTIONS.OPEN_SOAI_PATH_PREVIEW)}" data-soai-path-title="${uiAttr(attachment.name)}" data-soai-path-content-part="${uiAttr(serializedContentPart)}"`;
    }
    const conversationId = toTrimmedStringOrNull(attachment.conversationId) ?? toTrimmedStringOrNull(context.dependencies.session.getCurrentConversationId());
    const attachmentId = toTrimmedStringOrNull(attachment.attachmentId);
    const contentType = toTrimmedStringOrNull(attachment.mimeType) ?? toTrimmedStringOrNull(attachment.type) ?? '';
    const previewType = toTrimmedStringOrNull(attachment.previewType) ?? classifyFileBrowserMimeType(contentType);
    if (conversationId !== null && attachmentId !== null && previewType !== null) {
        const previewUrl = buildWebuiConversationAttachmentContentPath(conversationId, attachmentId, false);
        const downloadUrl = buildWebuiConversationAttachmentContentPath(conversationId, attachmentId, true);
        const contentLength = isNonNegativeInteger(attachment.sizeBytes) ? attachment.sizeBytes : isNonNegativeInteger(attachment.size) ? attachment.size : 0;
        return uiHtml` data-action="${uiAttr(CHAT_ACTIONS.OPEN_SOAI_FILE_PREVIEW)}" data-soai-attachment-id="${uiAttr(attachmentId)}" data-soai-file-conversation-id="${uiAttr(conversationId)}" data-soai-file-preview-type="${uiAttr(previewType)}" data-soai-file-preview-url="${uiAttr(previewUrl)}" data-soai-file-download-url="${uiAttr(downloadUrl)}" data-soai-file-title="${uiAttr(attachment.name)}" data-soai-file-content-type="${uiAttr(contentType)}" data-soai-file-content-length="${uiAttr(contentLength)}"`;
    }
    return imageActionAttributes.html.length > 0 ? imageActionAttributes : undefined;
};

const renderImageAttachmentMedia = (context: ChatUIManagerContext, attachment: ChatAttachment, statusKey: ChatAttachment['parseStatus'], previewUrl: string | null, iconName: IconName): { markup: TrustedHtml; actionAttributes: TrustedHtml } => {
    const icon = context.dependencies.getCachedIcon(iconName, { size: 20, strokeWidth: 1.5 });
    const loadingOverlay = statusKey === 'processing' ? uiHtml`<span class="file-preview-image-loading" data-presence data-presence-atomic data-presence-visual-only aria-hidden="true"><span class="loading-spinner file-preview-image-spinner" aria-hidden="true"></span></span>` : EMPTY_UI_HTML;
    if (previewUrl !== null) {
        const srcValue = context.dependencies.sanitizer.image(previewUrl);
        if (srcValue) {
            const openAction = resolveImageAttachmentOpenAction(context, attachment, srcValue);
            return {
                markup: uiHtml`<span class="chat-attachment-visual" data-attachment-image-state="loading" data-attachment-processing-state="${uiAttr(statusKey)}"><span class="file-preview-leading-icon" aria-hidden="true">${icon}</span><img src="${uiAttr(srcValue)}" alt="${uiAttr(attachment.name)}" loading="lazy" decoding="async" data-chat-attachment-thumbnail="true"/>${loadingOverlay}</span>`,
                actionAttributes: renderChatMultimediaPreviewActionAttributes(openAction)
            };
        }
    }
    return {
        markup: uiHtml`<span class="chat-attachment-visual" data-attachment-image-state="error" data-attachment-processing-state="${uiAttr(statusKey)}"><span class="file-preview-leading-icon" aria-hidden="true">${icon}</span>${loadingOverlay}</span>`,
        actionAttributes: EMPTY_UI_HTML
    };
};

function updateAttachmentsPreview(context: ChatUIManagerContext): void {
    const preview = getElement(context, 'preview');
    if (!preview) {
        return;
    }
    if (context.dependencies.session.privateDraft?.()) return updateDraftPreview(context);
    context.dependencies.drafts.refreshDraftKnowledgeAttachments();

    const ingestion = context.dependencies.drafts.getRagIngestionStatus();
    const knowledgeRows = renderKnowledgeRows(context);
    const ingestionHasAuthoritativeRow = ingestion ? (context.dependencies.drafts.getDraftKnowledgeAttachments()?.some((summary) => knowledgeSummaryMatchesIngestion(summary, ingestion)) ?? false) : false;
    const showIngestion = Boolean(ingestion && (ingestion.state === 'running' || ingestion.state === 'paused' || ingestion.state === 'submitted') && !ingestionHasAuthoritativeRow);

    const attachments = context.dependencies.drafts.getAttachments();
    const items = dom.resolve('.chat-draft-items', preview);
    if (items instanceof HTMLElement) syncSpeechAttachmentGuidance(context, items, attachments ?? []);
    const removeIcon = context.dependencies.getCachedIcon('close', { size: 12, strokeWidth: 2.2 });

    const attachmentRows: DraftPreviewEntry[] = [];
    const previewAttachments = isArray(attachments) ? [...attachments].reverse() : [];
    for (const attachment of previewAttachments) {
        if (!attachment) {
            continue;
        }
        if (!isString(attachment.name) || !attachment.name.trim()) {
            continue;
        }

        const statusKey = attachment.parseStatus;
        if (statusKey !== 'ready' && statusKey !== 'processing' && statusKey !== 'error') {
            continue;
        }

        const record = attachment.soaiPathRecord;
        const soaiPath = isSoaiPathDraftRecord(record) ? record : null;
        const isSoaiPathLink = soaiPath !== null;
        const iconName = resolveDraftAttachmentIconName(attachment);
        const baseStatusLabel = attachment.statusCheckUnavailable === true ? i18n.t('chat.attachments.status.checkUnavailable') : attachment.state === 'unused' ? i18n.t('chat.attachments.unavailableReupload') : isSoaiPathLink && !attachment.isImage ? i18n.t('chat.attachments.status.soaiPathLink') : resolveDraftAttachmentStatusLabel(statusKey);

        const media = attachment.isImage ? renderImageAttachmentMedia(context, attachment, statusKey, resolvePhysicalAttachmentPreviewUrl(context.dependencies.session.getCurrentConversationId(), attachment), iconName) : null;
        const statusLabel = isSoaiPathLink ? baseStatusLabel : appendPhysicalAttachmentProviderStatus(attachment, baseStatusLabel);
        attachmentRows.push({
            id: `attachment:${attachment.id}`,
            addedAtMs: attachment.draftAddedAtMs ?? attachment.createdAtMs ?? soaiPath?.contentPart.resolvedAtMs ?? 0,
            html: buildChatFilePreviewItemDocumentMarkup({
                leadingVisualMarkup: media?.markup ?? renderLeadingIcon(context, iconName),
                interactiveBodyAttributesMarkup: resolveDraftAttachmentOpenAttributes(context, attachment, media?.actionAttributes ?? EMPTY_UI_HTML),
                interactiveBodyLabel: attachment.name,
                nameHtml: uiText(attachment.name),
                statusHtml: uiText(statusLabel),
                showSpinner: media === null && statusKey === 'processing' && attachment.statusCheckUnavailable !== true,
                actionButtonMarkup: renderDraftFileRemoval(attachment.id, removeIcon),
                soaiPathLink: isSoaiPathLink
            })
        });
    }

    const ingestionId = ingestion?.clientBatchId ? `knowledge-client:${ingestion.clientBatchId}` : `knowledge-ingestion:${context.dependencies.session.getCurrentConversationId() ?? 'active'}`;
    const ingestionRow =
        showIngestion && ingestion
            ? (() => {
                  const title = i18n.t('chat.ingestion.title');
                  const statusText =
                      ingestion.state === 'submitted'
                          ? i18n.t('chat.ingestion.filesSubmitted')
                          : ingestion.state === 'paused'
                            ? i18n.t('chat.ingestion.status.paused', {
                                  completed: ingestion.succeeded + ingestion.failed + ingestion.skipped,
                                  total: ingestion.total,
                                  queued: ingestion.queued,
                                  'in_flight': ingestion.inFlight,
                                  failed: ingestion.failed,
                                  skipped: ingestion.skipped
                              })
                            : i18n.t('chat.ingestion.status.running', {
                                  completed: ingestion.succeeded + ingestion.failed + ingestion.skipped,
                                  total: ingestion.total,
                                  queued: ingestion.queued,
                                  'in_flight': ingestion.inFlight,
                                  failed: ingestion.failed,
                                  skipped: ingestion.skipped
                              });
                  const cancelLabel = i18n.t('chat.ingestion.cancel');
                  const cancelAction = CHAT_ACTIONS.CANCEL_RAG_INGESTION;
                  const cancelIcon = context.dependencies.getCachedIcon('stop', CHAT_ICON_SIZE_SM);
                  const cancelButtonMarkup = uiHtml`<button type="button" class="ui-round-button ui-round-button--delete remove-file-btn" data-action="${uiAttr(cancelAction)}" aria-label="${uiAttr(cancelLabel)}" data-tooltip="${uiAttr(cancelLabel)}">${cancelIcon}</button>`;
                  return {
                      addedAtMs: context.state.draftAttachmentEntries.find((entry) => entry.id === ingestionId)?.addedAtMs ?? serverEpochMs(),
                      id: ingestionId,
                      html: buildChatFilePreviewItemDocumentMarkup({
                          leadingVisualMarkup: renderLeadingIcon(context, 'file-database'),
                          nameHtml: uiText(title),
                          statusHtml: uiText(statusText),
                          showSpinner: ingestion.state === 'running' || ingestion.state === 'submitted',
                          actionButtonMarkup: cancelButtonMarkup
                      })
                  };
              })()
            : null;

    const allEntries = ingestionRow === null ? [...attachmentRows, ...knowledgeRows] : [...attachmentRows, ingestionRow, ...knowledgeRows];
    context.state.draftAttachmentEntries = allEntries;
    updateDraftPreview(context);
}

export { updateAttachmentsPreview };
