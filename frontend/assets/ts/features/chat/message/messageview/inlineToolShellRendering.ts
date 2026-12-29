/* SoAI - Inline shell transcript rendering [frontend/assets/ts/features/chat/message/messageview/inlineToolShellRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { formatTerminalControlCharacters, parseAnsiSegments } from '@core/ansi/sgrSegments.ts';
import { i18n } from '@core/i18n/index.ts';
import { isFiniteInteger, isString } from '@core/typeGuards.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { renderInlineToolDisclosure } from '@features/chat/message/inlineToolDisclosure.ts';
import { renderStructuredFields } from '@features/chat/message/messageview/inlineToolFieldRendering.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';

interface InlineShellRenderingOptions {
    fields: JsonObject;
    request: JsonObject | null;
    scrollKeyPrefix: string | null;
    hasWindow: boolean;
}

const renderInlineShellTranscript = (host: ChatMessageRenderHost, options: InlineShellRenderingOptions): string | null => {
    const { output, 'exit_code': exitCode, 'session_id': sessionId, ...remaining } = options.fields;
    if (!isString(output) || output.length === 0) return null;
    const fieldOptions = { depth: 0, scrollKeyPrefix: options.scrollKeyPrefix, path: [], rawOutput: options.hasWindow };
    const command = options.request?.['cmd'];
    const commandHtml = isString(command) && command.trim() !== '' ? `<div class="inline-tool-shell-command inline-tool-shell-surface" data-shell-frame-part="command" dir="ltr"><span aria-hidden="true">$</span><code>${host.escapeHtml(command)}</code></div>` : '';
    const summary: JsonObject = {};
    if (isFiniteInteger(exitCode)) summary['exit_code'] = exitCode;
    else if (exitCode !== undefined) remaining['exit_code'] = exitCode;
    if (isFiniteInteger(sessionId)) summary['session_id'] = sessionId;
    else if (sessionId !== undefined) remaining['session_id'] = sessionId;
    const summaryHtml = renderStructuredFields(host, summary, fieldOptions);
    const outputHtml = renderStructuredFields(host, { output }, { ...fieldOptions, rawOutput: true });
    const label = i18n.t('chat.toolActivity.transcript');
    const copyLabel = i18n.t('common.copy');
    const copyAttribute = host.escapeAttribute(copyLabel);
    const plainOutput = formatTerminalControlCharacters(
        parseAnsiSegments(output)
            .map((segment) => segment.text)
            .join('')
    );
    const residualFields = renderStructuredFields(host, remaining, fieldOptions);
    const copy = `<button type="button" class="ui-button ui-button--sm ui-variant-neutral inline-tool-shell-copy" aria-label="${copyAttribute}" data-tooltip="${copyAttribute}" data-action="${CHAT_ACTIONS.COPY_CODE_BLOCK}" data-code="${host.escapeAttribute(encodeURIComponent(plainOutput.toWellFormed()))}">${host.escapeHtml(copyLabel)}</button>`;
    const metadata = residualFields ? renderInlineToolDisclosure(host, 'shell-details', 'inline-tool-result-meta', i18n.t('chat.toolActivity.details'), residualFields) : '';
    const tty = options.request?.['tty'];
    const emulator = tty === undefined || tty === null || tty === false ? '<div class="inline-tool-shell-emulator" hidden></div>' : '';
    return `<div class="inline-tool-shell"><div class="inline-tool-shell-frame" role="group" aria-label="${host.escapeAttribute(label)}">${commandHtml}<div class="inline-tool-shell-screen inline-tool-shell-surface" data-shell-frame-part="screen" dir="ltr">${outputHtml}${emulator}</div><div class="inline-tool-shell-footer" data-shell-frame-part="footer">${summaryHtml}${copy}</div></div>${metadata}</div>`;
};

export { renderInlineShellTranscript };
