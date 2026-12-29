/* SoAI - Chat page token counter rendering [frontend/assets/ts/pages/chat/widgets/tokencounter/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import type { TokenUsageSnapshot } from '@core/api/contracts/tokenUsageContracts.ts';
import { resolveTokenCounterErrorNotificationMessage } from '@features/chat/public.ts';
import { resolveTokenCounterViewModel } from '@pages/chat/widgets/tokencounter/tokenCounterViewModel.ts';
import type { TokenCounterHost, TokenCounterMode } from '@pages/chat/widgets/tokencounter/contracts.ts';
import type { TokenCounterUsageRateTracker } from '@pages/chat/widgets/tokencounter/tokenCounterUsageRateTracker.ts';
import type { ChatTokenCountErrorEvent } from '@core/realtime/eventcontracts/chatControlContracts.ts';

interface TokenCounterErrorState {
    notificationMessage: string;
    usage: TokenUsageSnapshot | null;
}

const reserveCounterWidth = (label: HTMLElement, mode: TokenCounterMode, text: string): void => {
    const previous = label.dataset['tokenReserve'];
    if (mode === 'inactive') {
        syncAttributeValue(label, 'data-token-reserve', null);
        return;
    }
    const template = text.replace(/\d/g, '0');
    const widthSample = mode === 'rate' ? template.replace(/^0+(?= )/, '$&.0') : template;
    if (previous && previous.endsWith(widthSample.slice(widthSample.indexOf(' '))) && previous.length >= widthSample.length) return;
    syncAttributeValue(label, 'data-token-reserve', '0' + widthSample);
};

const renderTokenCounter = (inputArguments: { host: TokenCounterHost; enabled: boolean; mode: TokenCounterMode; usageTracker: TokenCounterUsageRateTracker }): void => {
    const buttons = inputArguments.host.requireTokenCounterButtons();
    const usage = inputArguments.enabled ? ((inputArguments.mode === 'tokens' ? inputArguments.usageTracker.getSteeringPreview() : null) ?? inputArguments.usageTracker.getLastTokenUsage()) : null;
    const tokensPerSecond = inputArguments.enabled ? inputArguments.usageTracker.resolveTokensPerSecond() : null;
    const viewModel = resolveTokenCounterViewModel({
        enabled: inputArguments.enabled,
        mode: inputArguments.mode,
        usage,
        tokensPerSecond
    });
    for (const button of buttons) {
        const label = inputArguments.host.requireTokenCounterLabel(button);
        inputArguments.host.pageDom.toggleClass(button, 'is-active', viewModel.isActive);
        inputArguments.host.pageDom.updateAttribute(button, 'aria-pressed', viewModel.isActive ? 'true' : 'false');
        inputArguments.host.pageDom.toggleClass(button, 'is-warning', viewModel.severity === 'warning');
        inputArguments.host.pageDom.toggleClass(button, 'is-critical', viewModel.severity === 'critical');
        if (button.classList.contains('chat-token-counter-inline')) reserveCounterWidth(label, viewModel.isActive ? inputArguments.mode : 'inactive', viewModel.labelText);
        syncTextContent(label, viewModel.labelText);
    }
};

const resolveTokenCounterErrorState = (event: ChatTokenCountErrorEvent): TokenCounterErrorState => {
    return {
        notificationMessage: resolveTokenCounterErrorNotificationMessage({ code: event.code, message: event.message, 'user_message': event.userMessage, details: event.details, 'trace_id': event.traceId }),
        usage: event.usagePreview
    };
};

export { renderTokenCounter, resolveTokenCounterErrorState };
