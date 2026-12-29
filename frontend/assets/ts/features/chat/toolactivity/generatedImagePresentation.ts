/* SoAI - Pure generated image widget presentation and visibility signatures [frontend/assets/ts/features/chat/toolactivity/generatedImagePresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getLocalizationSnapshot } from '@core/localization/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { resolvePayloadRecord } from '@features/chat/toolactivity/payloadReaders.ts';
import { isPositiveInteger, isString, isNonNegativeInteger, isNullOrUndefined } from '@core/typeGuards.ts';
import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import type { ContentPreviewShareSource } from '@core/ui/modals/contentpreview/types.ts';
import type { ToolActivityItem } from '@features/chat/ChatTypes.ts';
import { resolveToolImageDescriptor, resolveOmittedToolImageDescriptor, resolveToolImageShareSource, buildInlineImageDataUrl, resolveImageDownloadName } from '@features/chat/toolactivity/toolImagePayload.ts';
import { isImageOperationToolName, normalizeToolLeafName } from '@features/chat/toolactivity/toolLeafName.ts';
import { resolveToolOutputTruncation } from '@features/chat/toolactivity/toolOutputPresentation.ts';
import { resolveToolResultMediaStateSignature } from '@features/chat/toolactivity/toolMediaSignatures.ts';

type ImagePresentationInput = Pick<ToolActivityItem, 'callId' | 'toolName' | 'status' | 'inputArguments' | 'result' | 'error' | 'startedAtMs' | 'durationMs'>;
type GeneratedImagePresentation = Readonly<{ sourceUrl: string; contentType: string; contentLength: number | null; shareSource: ContentPreviewShareSource | null; label: string; prompt: string; geometry: Readonly<{ width: number; height: number }> | null; signature: string }>;

const resolveImageGeometry = (record: JsonValue | undefined): Readonly<{ width: number; height: number }> | null => {
    if (!isJsonObject(record)) return null;
    const width = record['width'];
    const height = record['height'];
    return isPositiveInteger(width) && isPositiveInteger(height) && Number.isSafeInteger(width) && Number.isSafeInteger(height) ? { width, height } : null;
};

const resolveGeneratedImagePresentation = (input: ImagePresentationInput): GeneratedImagePresentation | null => {
    if (!isImageOperationToolName(input.toolName) || input.status !== 'completed' || input.error?.trim()) return null;
    const toolLeafName = normalizeToolLeafName(input.toolName);
    const descriptor = resolveToolImageDescriptor(input.result, { toolLeafName });
    const omitted = resolveOmittedToolImageDescriptor(input.result, { toolLeafName });
    const argumentsRecord = isJsonObject(input.inputArguments) ? input.inputArguments : null;
    const prompt = isString(argumentsRecord?.['prompt']) ? argumentsRecord['prompt'] : '';
    const geometry = resolveImageGeometry(descriptor?.record ?? omitted?.record ?? input.result) ?? resolveImageGeometry(input.inputArguments);
    const payload = descriptor?.payload ?? null;
    const resultRecord = descriptor?.record ?? omitted?.record ?? resolvePayloadRecord(input.result);
    if (resultRecord === null || !isNullOrUndefined(resultRecord['error']) || resultRecord['isError'] === true) return null;
    const contentType = payload?.contentType ?? resultRecord['content_type'];
    if (!isString(contentType) || !['image/png', 'image/jpeg', 'image/webp'].includes(contentType)) return null;
    const inlineUrl = payload === null ? '' : buildInlineImageDataUrl(payload.contentType, payload.imageBase64);
    const shareSource = resolveToolImageShareSource(resultRecord, inlineUrl, resolveImageDownloadName(contentType, 'soai-generated-image.png'));
    let sourceUrl: string;
    if (payload !== null) sourceUrl = inlineUrl;
    else if (shareSource?.type === 'studio') sourceUrl = `/api/v1/studio/tasks/${encodeURIComponent(shareSource.taskId)}/outputs/${String(shareSource.outputIndex)}`;
    else return null;
    const contentLength = payload?.contentLength ?? (isNonNegativeInteger(resultRecord['size_bytes']) ? resultRecord['size_bytes'] : null);
    const localization = getLocalizationSnapshot();
    const label = toolLeafName === 'generate_image' ? i18n.t('chat.message.generatedImage') : i18n.t('chat.toolActivity.image');
    const signature = JSON.stringify([localization.preferences.language, localization.locale, localization.dateOrder, localization.hour12, input.callId, toolLeafName, payload === null ? sourceUrl : null, shareSource?.type === 'inline' ? shareSource.filename : shareSource, prompt, geometry, input.startedAtMs ?? null, input.durationMs ?? null, resolveToolOutputTruncation(input.result), resolveToolResultMediaStateSignature(input.result, { toolLeafName })]);
    return { sourceUrl, contentType, contentLength, shareSource, label, prompt, geometry, signature };
};

export { resolveGeneratedImagePresentation };
export type { GeneratedImagePresentation };
