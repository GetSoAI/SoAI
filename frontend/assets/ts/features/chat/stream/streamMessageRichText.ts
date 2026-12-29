/* SoAI - Chat feature stream message rich text [frontend/assets/ts/features/chat/stream/streamMessageRichText.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncAttributeValue } from '@core/dom/patching.ts';
import { normalizeMultilineInput } from '@core/richtextrenderer/mappers.ts';
import { resolveStreamingMutableSource, streamingMarkdownAppendRequiresCanonicalRender } from '@core/richtextrenderer/streamingBlockProjection.ts';
import type { StreamingElementCache } from '@features/chat/stream/streamDomCache.ts';
import type { StreamMessageManager } from '@features/chat/stream/streamMessageRenderingContracts.ts';
import { renderStreamingRichTextRegion } from '@features/chat/stream/streamRichTextRegionRendering.ts';
import { appendStreamingTailText, resolveStreamingTailContinuation } from '@features/chat/stream/streamRichTextTailContinuation.ts';

type StreamRichTextUpdateResult = {
    updated: boolean;
    needsPostRender: boolean;
    postRenderTargets: HTMLElement[];
};

type StreamRichTextSource = { text: string; textDelta?: never } | { text?: never; textDelta: string };

const STREAM_RICH_TEXT_DELTA_CHARS = 768;

const resolveStreamingAppendText = (inputArguments: { cached: StreamingElementCache; text: string; streamTextRunKey: string }): string => {
    if (inputArguments.cached.activeStreamTextRunKey !== inputArguments.streamTextRunKey) {
        return inputArguments.text;
    }
    return inputArguments.text.slice(inputArguments.cached.richTextProjection?.source.length ?? 0);
};

const resolveStreamingTextContinuation = (inputArguments: { cached: StreamingElementCache; text: string; appendText: string; streamTextRunKey: string; renderEpoch: number }): HTMLElement | null => {
    const projection = inputArguments.cached.richTextProjection;
    if (projection === null || inputArguments.appendText.length === 0 || inputArguments.cached.richTextRenderEpoch !== inputArguments.renderEpoch) {
        return null;
    }
    if (inputArguments.cached.activeStreamTextRunKey !== inputArguments.streamTextRunKey || !inputArguments.text.startsWith(projection.source)) {
        return null;
    }
    if (inputArguments.text.length - projection.source.length >= STREAM_RICH_TEXT_DELTA_CHARS) {
        return null;
    }
    const tail = inputArguments.cached.streamTextTail;
    if (!(tail instanceof HTMLElement)) return null;
    const source = resolveStreamingMutableSource(projection);
    return streamingMarkdownAppendRequiresCanonicalRender(source, inputArguments.appendText) ? null : resolveStreamingTailContinuation(tail, source);
};

export const updateStreamRichTextFromText = (inputArguments: StreamRichTextSource & { streamTextRunKey: string; cached: StreamingElementCache; messageManager: StreamMessageManager }): StreamRichTextUpdateResult => {
    const { streamTextRunKey, cached, messageManager } = inputArguments;
    let text: string;
    if (inputArguments.textDelta === undefined) {
        text = normalizeMultilineInput(inputArguments.text);
    } else {
        const projection = cached.richTextProjection;
        if (projection === null) {
            throw new Error('Verified streaming text append requires a rich-text projection');
        }
        text = `${projection.source}${normalizeMultilineInput(inputArguments.textDelta)}`;
    }
    const appendText = resolveStreamingAppendText({ cached, text, streamTextRunKey });
    const renderEpoch = messageManager.getWorkerRenderEpoch();
    const continuation = resolveStreamingTextContinuation({ cached, text, appendText, streamTextRunKey, renderEpoch });
    cached.activeStreamTextRunKey = streamTextRunKey;
    if (cached.streamText instanceof HTMLElement) {
        syncAttributeValue(cached.streamText, 'data-stream-rich-text', 'true');
    }
    if (continuation !== null) {
        const projection = cached.richTextProjection;
        if (projection === null) throw new Error('Streaming rich-text projection disappeared during an incremental append');
        appendStreamingTailText(continuation, appendText);
        cached.richTextProjection = { ...projection, source: text };
        return { updated: true, needsPostRender: false, postRenderTargets: [] };
    }
    const renderResult = renderStreamingRichTextRegion({
        cached,
        messageManager,
        source: text,
        verifiedAppend: inputArguments.textDelta !== undefined
    });
    return {
        updated: renderResult.updated,
        needsPostRender: renderResult.postRenderTargets.length > 0,
        postRenderTargets: renderResult.postRenderTargets
    };
};
