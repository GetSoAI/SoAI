/* SoAI - Chat feature message timeline render items [frontend/assets/ts/features/chat/message/messageTimelineRenderItems.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { collectActivityGroup, summarizeActivities } from '@features/chat/message/activityGroups.ts';
import type { InlineToolActivitySegment, MessageSegment } from '@features/chat/message/messageSegments.ts';
import { resolveInlineActivityDetailsSignature, resolveTimelineBaseSegmentSignature } from '@features/chat/message/messageSegmentSignatures.ts';
import type { MessageRenderOptions } from '@features/chat/message/messageview/types.ts';
import { createLoadingActivityToggleSegmentResolver, resolveLoadingActivityToggleEnabled } from '@features/chat/message/messageview/loadingActivityToggleEnabled.ts';
import { resolveTimelineSegmentKey } from '@features/chat/message/messageTimelineSegmentKeys.ts';
import { isInlineRefreshActivitySegment, isInlineTimelineSequenceSegment } from '@features/chat/message/messageSegmentTypes.ts';
import { resolveGeneratedImagePresentation, type GeneratedImagePresentation } from '@features/chat/toolactivity/generatedImagePresentation.ts';

type TimelineRenderItem = { key: string; signature: string; markup: string; textSource: string | null };
type TimelineRenderSegment = (segments: MessageSegment[], options: MessageRenderOptions) => string;
type TimelineImageRenderer = (segment: InlineToolActivitySegment, image: GeneratedImagePresentation) => string;
type ActiveTextSlot = { markup: string };
type ActiveTimelineTextRun = { key: string; text: string };

type TimelineRenderItemsResult = {
    activeTextRun: ActiveTimelineTextRun | null;
    items: TimelineRenderItem[];
};

const resolveInlineActivityShellSignature = (segment: MessageSegment, baseSignature: string, nowMs: number): string => {
    if ((segment.type === 'inline_tool_activity' || segment.type === 'inline_thinking_activity') && segment.collapsed === false) {
        return [baseSignature, resolveInlineActivityDetailsSignature({ ...segment, collapsed: false }, nowMs)].join('|');
    }
    return baseSignature;
};

const resolveActiveTextSegmentIndex = (segments: MessageSegment[]): number => {
    let activeIndex = -1;
    for (let index = 0; index < segments.length; index += 1) {
        const segment = segments[index];
        if (segment?.type === 'text' && segment.isStreamingActive === true) {
            if (activeIndex !== -1) {
                throw new Error('Timeline contains multiple active text segments');
            }
            activeIndex = index;
        }
    }
    return activeIndex;
};

const renderTimelineSegmentMarkup = (inputArguments: { segment: MessageSegment; key: string; renderTimeMs: number; renderSegment: TimelineRenderSegment; cache: { markupByKey: Map<string, string> | null; signatureByKey: Map<string, string> | null }; loadingActivityToggleEnabled: boolean; sortableTextTables: boolean }): TimelineRenderItem | null => {
    const baseSignature = resolveInlineActivityShellSignature(inputArguments.segment, resolveTimelineBaseSegmentSignature(inputArguments.segment, inputArguments.renderTimeMs), inputArguments.renderTimeMs);
    const interactionSignature = inputArguments.segment.type === 'text' ? [baseSignature, inputArguments.sortableTextTables ? 'sortable_tables' : 'static_tables'].join('|') : baseSignature;
    const signature = inputArguments.segment.type === 'inline_loading_activity' ? [interactionSignature, inputArguments.loadingActivityToggleEnabled ? 'toggle_enabled' : 'toggle_disabled'].join('|') : interactionSignature;
    const cachedSignature = inputArguments.cache.signatureByKey?.get(inputArguments.key) ?? null;
    const cachedMarkup = cachedSignature === signature ? (inputArguments.cache.markupByKey?.get(inputArguments.key) ?? null) : null;
    const fromCache = !!(cachedMarkup && cachedMarkup.trim().length > 0);
    const rendered = fromCache
        ? cachedMarkup
        : inputArguments.renderSegment([inputArguments.segment], {
              loadingActivityToggleEnabled: inputArguments.loadingActivityToggleEnabled,
              sortableTextTables: inputArguments.sortableTextTables
          });
    if (!rendered) {
        return null;
    }
    const markup = !fromCache && inputArguments.segment.type === 'text' ? `<div class="message-stream-text-block">${rendered}</div>` : rendered;
    return { key: inputArguments.key, signature, markup, textSource: inputArguments.segment.type === 'text' ? inputArguments.segment.value : null };
};

const isCollapsedActivitySegment = (segment: MessageSegment): boolean => isInlineRefreshActivitySegment(segment) || isInlineTimelineSequenceSegment(segment);

const buildTimelineRenderItems = (inputArguments: { segments: MessageSegment[]; renderSegment: TimelineRenderSegment; groupSimilarActivities?: boolean; renderImage?: TimelineImageRenderer; collapseActivities?: boolean; nowMs: number; cache?: { markupByKey: Map<string, string> | null; signatureByKey: Map<string, string> | null }; activeTextSlot?: ActiveTextSlot | null; sortableTextTables?: boolean }): TimelineRenderItemsResult => {
    const occurrences = new Map<string, number>();
    const items: TimelineRenderItem[] = [];
    const renderedImageKeys = new Set<string>();
    const renderTimeMs = inputArguments.nowMs;
    const cache = inputArguments.cache ?? { markupByKey: null, signatureByKey: null };
    const activeTextSegmentIndex = inputArguments.activeTextSlot ? resolveActiveTextSegmentIndex(inputArguments.segments) : -1;
    const loadingActivityToggleEnabled = resolveLoadingActivityToggleEnabled(inputArguments.segments);
    const resolveLoadingActivityToggleForSegment = createLoadingActivityToggleSegmentResolver(loadingActivityToggleEnabled);
    let activeTextRun: ActiveTimelineTextRun | null = null;

    for (let index = 0; index < inputArguments.segments.length; index++) {
        const segment = inputArguments.segments[index];
        if (!segment) {
            continue;
        }
        const key = resolveTimelineSegmentKey(segment, index, occurrences);
        const group = inputArguments.groupSimilarActivities && !inputArguments.collapseActivities ? collectActivityGroup(inputArguments.segments, index) : null;
        if (group) {
            const summary = summarizeActivities(group.calls);
            const rowSignatures = group.rows.map((row) => resolveInlineActivityShellSignature(row, resolveTimelineBaseSegmentSignature(row, renderTimeMs), renderTimeMs));
            const signature = JSON.stringify([summary.segment.status, summary.segment.startedAtMs ?? null, summary.segment.durationMs ?? null, summary.partlyFailed, summary.expanded, rowSignatures]);
            const cached = cache.signatureByKey?.get(key) === signature ? cache.markupByKey?.get(key) : null;
            const markup = cached ?? inputArguments.renderSegment(group.rows, { activityGroup: summary });
            items.push({ key, signature, markup, textSource: null });
            while (index < group.endIndex) {
                index += 1;
                const absorbed = inputArguments.segments[index];
                if (absorbed) resolveTimelineSegmentKey(absorbed, index, occurrences);
            }
            continue;
        }
        if (segment.type === 'text' && inputArguments.activeTextSlot && index === activeTextSegmentIndex) {
            activeTextRun = { key, text: segment.value };
            items.push({
                key,
                signature: 'stream_text_slot',
                markup: inputArguments.activeTextSlot.markup,
                textSource: segment.value
            });
            continue;
        }
        if (!inputArguments.collapseActivities || !isCollapsedActivitySegment(segment)) {
            const item = renderTimelineSegmentMarkup({
                segment,
                key,
                renderTimeMs,
                renderSegment: inputArguments.renderSegment,
                cache,
                loadingActivityToggleEnabled: resolveLoadingActivityToggleForSegment(segment),
                sortableTextTables: inputArguments.sortableTextTables === true
            });
            if (item) items.push(item);
        }
        if (inputArguments.renderImage && segment.type === 'inline_tool_activity' && segment.callId.trim()) {
            const imageKey = `image_widget:${segment.callId.trim()}`;
            if (renderedImageKeys.has(imageKey)) continue;
            const image = resolveGeneratedImagePresentation(segment);
            if (image === null) continue;
            const cachedMarkup = cache.signatureByKey?.get(imageKey) === image.signature ? cache.markupByKey?.get(imageKey) : null;
            const markup = cachedMarkup || inputArguments.renderImage(segment, image);
            if (markup) {
                renderedImageKeys.add(imageKey);
                items.push({ key: imageKey, signature: image.signature, markup, textSource: null });
            }
        }
    }

    return { activeTextRun, items };
};

export { buildTimelineRenderItems, isCollapsedActivitySegment };
export type { TimelineImageRenderer, TimelineRenderItem };
