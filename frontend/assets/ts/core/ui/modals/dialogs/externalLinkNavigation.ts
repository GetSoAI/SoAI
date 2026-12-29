/* SoAI - External navigation for mounted pages and dialogs [frontend/assets/ts/core/ui/modals/dialogs/externalLinkNavigation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getWindowOpen } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { isPresentationOwnerActive } from '@core/presentationOwner.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { securityApi } from '@core/security/public.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import type { ExternalLinkOptions } from '@core/ui/modals/dialogs/types.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';

const linkLabels = (type: string | undefined, scope: string | undefined): Omit<ExternalLinkOptions, 'owner'> => {
    if (type === 'about-website' || type === 'about-documentation') {
        return {
            title: i18n.t('about.confirmations.externalLink'),
            message: i18n.t('about.confirmations.externalLinkMessage'),
            confirmText: i18n.t('about.confirmations.externalLinkConfirm'),
            cancelText: i18n.t('about.confirmations.externalLinkCancel')
        };
    }
    if (type === 'help-website' || type === 'help-source-code') {
        return {
            title: i18n.t('help.confirmations.externalLink'),
            message: type === 'help-source-code' ? i18n.t('help.confirmations.sourceCodeMessage') : i18n.t('help.confirmations.externalLinkMessage'),
            confirmText: i18n.t('help.confirmations.externalLinkConfirm'),
            cancelText: i18n.t('help.confirmations.externalLinkCancel')
        };
    }
    if (type === 'model-repository') {
        return {
            title: i18n.t('models.confirmations.externalLink'),
            message: i18n.t('models.confirmations.externalLinkMessage'),
            confirmText: i18n.t('models.confirmations.externalLinkConfirm'),
            cancelText: i18n.t('models.confirmations.externalLinkCancel')
        };
    }
    if (type === 'backend-documentation') {
        return {
            title: i18n.t('modelDetail.confirmations.externalLink'),
            message: i18n.t('modelDetail.confirmations.externalLinkMessage'),
            confirmText: i18n.t('modelDetail.confirmations.externalLinkConfirm'),
            cancelText: i18n.t('modelDetail.confirmations.externalLinkCancel')
        };
    }
    if (scope === 'plugins' || type === 'plugins-docs-cta') {
        return {
            title: i18n.t('plugins.confirmations.externalLink'),
            message: type === 'plugins-docs-cta' ? i18n.t('plugins.confirmations.externalLinkMessageCta') : i18n.t('plugins.confirmations.externalLinkMessage'),
            confirmText: i18n.t('plugins.confirmations.externalLinkConfirm'),
            cancelText: i18n.t('plugins.confirmations.externalLinkCancel')
        };
    }
    return { title: i18n.t('plugins.confirmations.externalLink'), confirmText: i18n.t('plugins.confirmations.externalLinkConfirm') };
};

const confirmExternalLink = async (owner: PresentationOwner, url: string, signal?: AbortSignal, scope?: string, type?: string): Promise<void> => {
    const dialogs = requireDialogsService();
    const options = { owner, url, signal };
    const confirmed = scope === 'chat' ? await dialogs.showChatExternalLinkModal({ ...options, ...(type === 'chat-path' ? { confirmText: i18n.t('chat.confirmations.externalPathConfirm') } : {}) }) : await dialogs.showExternalLinkModal({ ...options, ...linkLabels(type, scope) });
    if (confirmed && !signal?.aborted && isPresentationOwnerActive(owner)) getWindowOpen()(url, '_blank', 'noopener,noreferrer');
};

const bindExternalLinks = (root: HTMLElement, owner: PresentationOwner, signal: AbortSignal, notify: (message: string, type: 'error', duration: number) => void = showNotification): void => {
    const activate = (event: Event): void => {
        if (event.defaultPrevented || !(event.target instanceof Element)) return;
        if (event.type === 'auxclick' && (!(event instanceof MouseEvent) || event.button !== 1)) return;
        const link = event.target.closest('.external-link-confirmation, a[href]');
        if (!(link instanceof HTMLElement) || !root.contains(link) || link.matches('[download], .confirmation-description-link')) return;
        const marked = link.classList.contains('external-link-confirmation');
        if (!marked && (!(link instanceof HTMLAnchorElement) || !securityApi.isAbsoluteHttpUrl(link.href) || link.origin === root.ownerDocument.location.origin)) return;
        event.preventDefault();
        const rawUrl = link.dataset['href'] || link.getAttribute('href');
        if (!rawUrl || rawUrl === '#' || link.getAttribute('aria-disabled') === 'true') return;
        const url = securityApi.sanitizeUrl(rawUrl, { allowRelative: false, allowDataImage: false, allowBlob: false });
        if (!url) {
            notify(i18n.t('ui.errors.invalidUrl'), 'error', 6000);
            return;
        }
        void confirmExternalLink(owner, url, signal, root.dataset['pageScope'] ?? root.dataset['section'], link.dataset['externalLinkType']).catch((error: Error) => {
            if (!isAbortError(error)) errorHandler.error('ExternalLink', 'Failed to open external link', ensureError(error));
        });
    };
    root.addEventListener('click', activate, { signal, capture: true });
    root.addEventListener('auxclick', activate, { signal, capture: true });
};

export { bindExternalLinks, confirmExternalLink };
