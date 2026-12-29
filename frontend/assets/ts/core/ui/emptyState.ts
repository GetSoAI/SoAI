/* SoAI - Shared UI empty state [frontend/assets/ts/core/ui/emptyState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderInlineLoadingStatusMarkup } from '@core/ui/loadingStatus.ts';
import { isTrustedHtml, securityApi, toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';

interface EmptyStateRenderOptions {
    icon?: TrustedHtml | string | null | undefined;
    title: string;
    loading?: boolean;
    message?: string | null | undefined;
    className?: string | undefined;
    iconClassName?: string | undefined;
    actions?: TrustedHtml | undefined;
}

const renderTrustedOrText = (value: TrustedHtml | string | null | undefined): string => {
    if (value === null || value === undefined) {
        return '';
    }
    if (isTrustedHtml(value)) {
        return value.html;
    }
    return securityApi.escapeHtml(value);
};

const renderEmptyState = (options: EmptyStateRenderOptions): TrustedHtml => {
    const className = options.className?.trim() || 'ui-empty-state';
    const iconClassName = options.iconClassName?.trim() || 'ui-empty-state__icon';
    const iconMarkup = renderTrustedOrText(options.icon);
    const title = options.loading ? renderInlineLoadingStatusMarkup({ text: options.title, loading: true }).html : securityApi.escapeHtml(options.title);
    const messageMarkup = options.message ? `<p data-modal-localize="text">${securityApi.escapeHtml(options.message)}</p>` : '';
    const actionsMarkup = options.actions ? `<div class="ui-empty-state__actions">${options.actions.html}</div>` : '';
    return toTrustedUiHtml(`<div class="${securityApi.escapeAttribute(className)}">${iconMarkup ? `<div class="${securityApi.escapeAttribute(iconClassName)}">${iconMarkup}</div>` : ''}<h3 data-modal-localize="text">${title}</h3>${messageMarkup}${actionsMarkup}</div>`);
};

export { renderEmptyState };
export type { EmptyStateRenderOptions };
