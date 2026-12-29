/* SoAI - Logging feature public surface [frontend/assets/ts/features/logging/public.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export { renderLogEntryRow } from '@features/logging/logEntryRendering.ts';
export { getLogStreamFailureMessage, shouldPresentTerminalLogFailure } from '@features/logging/logStreamFailure.ts';
export { LogStream } from '@features/logging/logstreamservice/service.ts';
export { LogStreamView } from '@features/logging/LogStreamView.ts';
export { CORE_LOG_SOURCE } from '@features/logging/logstreamservice/constants.ts';
export { bindLogSelectionCopy } from '@features/logging/logClipboard.ts';
export type { LogStreamEvent } from '@features/logging/logstreamservice/types.ts';
