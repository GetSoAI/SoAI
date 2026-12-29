/* SoAI - Assistant generated image activity card [frontend/assets/ts/features/chat/message/messageview/assistantGeneratedImageWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { buildQueryRoute } from '@core/routing/router/queryParameters.ts';
import type { InlineMediaOpenAction } from '@features/chat/message/enhancers/inlineMultimediaCardTypes.ts';
import { renderChatMultimediaPreviewActionAttributes, resolveChatMultimediaPreviewSourceReferenceForUrl } from '@features/chat/message/multimediaPreviewDataset.ts';
import { SPEECH_EXCLUDE_ATTRIBUTE } from '@features/chat/message/speechConstants.ts';
import { renderAssistantActivityWidgetFooter } from '@features/chat/message/messageview/assistantActivityWidgetFooter.ts';
import { shouldRenderActivityDuration } from '@features/chat/message/messageview/activityDurationDisplay.ts';
import { resolveInlineToolActivityDurationLabel } from '@features/chat/message/messageview/inlineToolDurationLabel.ts';
import type { ChatMessageRenderHost, InlineToolActivitySegment } from '@features/chat/message/messageview/types.ts';
import type { GeneratedImagePresentation } from '@features/chat/toolactivity/generatedImagePresentation.ts';
import { resolveImageDownloadName } from '@features/chat/toolactivity/toolImagePayload.ts';

const STUDIO_HANDOFF_INTENTS: readonly ('edit' | 'upscale')[] = ['edit', 'upscale'];

const IMAGE_WIDGET_CALL_ID_ATTRIBUTE = 'data-image-widget-call-id';

const IMAGE_WIDGET_ICON_OPTIONS = Object.freeze({ size: 16, strokeWidth: 1.5 });

const renderStudioHandoffs = (host: ChatMessageRenderHost, source: InlineMediaOpenAction['shareSource']): string => {
    if (source?.type !== 'studio') return '';
    const output = String(source.outputIndex + 1);
    return STUDIO_HANDOFF_INTENTS.map((intent) => {
        const label = intent === 'edit' ? i18n.t('studio.mode.edit') : i18n.t('studio.mode.upscale');
        const href = buildQueryRoute('#studio', { task: source.taskId, output, intent });
        const variant = intent === 'edit' ? 'ui-variant-warning' : 'ui-variant-neutral';
        const icon = host.getIconHtml(intent === 'edit' ? 'edit' : 'fullscreen', IMAGE_WIDGET_ICON_OPTIONS);
        return `<a class="ui-button ui-button--sm ${variant}" href="${host.escapeAttribute(href)}">${icon}${host.escapeHtml(label)}</a>`;
    }).join('');
};

const renderAssistantGeneratedImageWidget = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment, model: GeneratedImagePresentation): string => {
    const title = model.label;
    const sanitizedSource = host.sanitizeImage(model.sourceUrl);
    if (sanitizedSource === null) return '';
    const duration = shouldRenderActivityDuration(host.getActivityDurationDisplayMode(), segment.status) ? resolveInlineToolActivityDurationLabel({ ...segment, nowMs: host.nowMs() }) : null;
    const durationHtml = duration === null ? '' : `<span class="assistant-image-widget__duration">${host.escapeHtml(duration)}</span>`;
    const geometry = model.geometry ?? { width: 1, height: 1 };
    const source = sanitizedSource;
    const downloadName = resolveImageDownloadName(model.contentType, 'soai-generated-image.png');
    const openAction: InlineMediaOpenAction = { type: 'image', previewUrl: source, openSourceUrl: source, title, downloadName, downloadUrl: null, contentType: model.contentType, contentLength: model.contentLength, shareSource: model.shareSource, sourceReference: resolveChatMultimediaPreviewSourceReferenceForUrl(source), requireMetadata: false };
    const attributes = renderChatMultimediaPreviewActionAttributes(openAction);
    const downloadAttributes = renderChatMultimediaPreviewActionAttributes(openAction, 'download');
    const media = `<img class="assistant-image-widget__backdrop" src="${host.escapeAttribute(source)}" alt="" aria-hidden="true" loading="lazy" decoding="async"><button type="button" class="assistant-image-widget__preview" aria-label="${host.escapeAttribute(title)}" data-tooltip="${host.escapeAttribute(title)}"${attributes.html}><img class="assistant-image-widget__image" src="${host.escapeAttribute(source)}" alt="${host.escapeAttribute(title)}" loading="lazy" decoding="async"></button>`;
    const downloadLabel = i18n.t('fileExplorer.modal.download');
    const actions = `<a class="ui-button ui-button--sm ui-variant-success" href="#" download="${host.escapeAttribute(downloadName)}"${downloadAttributes.html} aria-label="${host.escapeAttribute(downloadLabel)}">${host.getIconHtml('download', IMAGE_WIDGET_ICON_OPTIONS)}${host.escapeHtml(downloadLabel)}</a>`;
    const startedAt = segment.startedAtMs === undefined ? '' : ` data-started-at-ms="${host.escapeAttribute(String(segment.startedAtMs))}"`;
    const settledDuration = segment.durationMs === undefined || segment.status === 'running' || segment.status === 'pending' ? '' : ` data-settled-duration-ms="${host.escapeAttribute(String(segment.durationMs))}"`;
    return `<section class="assistant-image-widget" ${SPEECH_EXCLUDE_ATTRIBUTE}="true" ${IMAGE_WIDGET_CALL_ID_ATTRIBUTE}="${host.escapeAttribute(segment.callId)}" data-image-widget-status="${host.escapeAttribute(segment.status)}"${startedAt}${settledDuration}><header class="assistant-image-widget__header"><span class="assistant-image-widget__title"><span class="assistant-image-widget__title-icon">${host.getIconHtml('file-image', IMAGE_WIDGET_ICON_OPTIONS)}</span><span class="assistant-image-widget__label">${host.escapeHtml(title)}</span></span><span class="assistant-image-widget__timing">${durationHtml}</span></header>${model.prompt ? `<p class="assistant-image-widget__prompt" dir="auto">${host.escapeHtml(model.prompt)}</p>` : ''}<div class="assistant-image-widget__stage" style="--assistant-image-aspect:${host.escapeAttribute(`${String(geometry.width)} / ${String(geometry.height)}`)}">${media}<p class="assistant-image-widget__load-error" role="status" data-presence data-presence-atomic data-presence-visual-only hidden>${host.escapeHtml(i18n.t('chat.activityWidgets.imageUnavailable'))}</p></div><div class="assistant-image-widget__actions" data-presence data-presence-atomic>${actions}${renderStudioHandoffs(host, model.shareSource)}</div>${renderAssistantActivityWidgetFooter(host, segment.startedAtMs)}</section>`;
};

export { IMAGE_WIDGET_CALL_ID_ATTRIBUTE, IMAGE_WIDGET_ICON_OPTIONS, renderAssistantGeneratedImageWidget };
