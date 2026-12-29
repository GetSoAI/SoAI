/* SoAI - Participant attachment cards and tray [frontend/assets/ts/features/chat/chatuimanager/peopleAttachments.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { buildChatFilePreviewItemDocumentMarkup, renderDraftFileRemoval } from '@features/chat/chatuimanager/filePreviewItemDocumentMarkup.ts';
import { resolveFileEntryIconName } from '@core/fileexplorerbrowser/entryIconResolution.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import type { PeopleMessage } from '@core/api/contracts/peopleChat.ts';
import { i18n } from '@core/i18n/index.ts';
import { uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import type { TrustedHtml } from '@core/security/public.ts';

import { getIconSync } from '@core/ui/icons/iconservice/public.ts';

type PeopleFile = PeopleMessage['files'][number];

const fileCard = (file: PeopleFile, draft: boolean | 'export'): TrustedHtml => {
    const name = file.name ?? i18n.t('chat.attachments.unavailableReupload');
    const icon = resolveFileEntryIconName({ name, mimeType: '', isDirectory: false });
    return buildChatFilePreviewItemDocumentMarkup({
        className: draft === true ? '' : 'chat-attachment-summary-card',
        leadingVisualMarkup: uiHtml`<span class="file-preview-leading-icon" aria-hidden="true">${getIconSync(icon, { size: 16, strokeWidth: 1.5 })}</span>`,
        nameHtml: uiText(name),
        statusHtml: uiText(file.size === null ? i18n.t('chat.attachments.status.error') : formatBytes(file.size)),
        showSpinner: false,
        interactiveBodyLabel: name,
        interactiveBodyAttributesMarkup: draft === 'export' ? undefined : uiHtml` data-action="${uiAttr(CHAT_ACTIONS.OPEN_SOAI_FILE_PREVIEW)}" data-people-file data-soai-attachment-id="${uiAttr(file.id)}" data-soai-file-title="${uiAttr(name)}" data-soai-file-content-length="${uiAttr(file.size ?? 0)}"${file.name ? '' : uiHtml` disabled`}`,
        actionButtonMarkup: draft === true ? renderDraftFileRemoval(file.id, getIconSync('close', { size: 12, strokeWidth: 2.2 })) : uiHtml``
    });
};

export { fileCard };
