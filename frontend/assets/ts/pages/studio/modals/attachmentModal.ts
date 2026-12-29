/* SoAI - Studio image attachment dialog definition [frontend/assets/ts/pages/studio/modals/attachmentModal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { createAttachModalDefinition, type AttachModalTab } from '@features/attachmodal/public.ts';

const STUDIO_ATTACHMENT_MODAL = 'studio-attachment-modal';
const STUDIO_ATTACHMENT_TABS: readonly AttachModalTab[] = ['upload', 'camera', 'browse', 'soaiLink'];

const studioAttachmentDefinition = createAttachModalDefinition(STUDIO_ATTACHMENT_TABS, {
    modalId: STUDIO_ATTACHMENT_MODAL,
    scope: 'studio',
    title: () => i18n.t('studio.references.add'),
    description: () => i18n.t('studio.references.dropHint'),
    imagesOnly: true,
    linkDescription: () => i18n.t('studio.references.soaiLinkHint'),
    notice: uiHtml`<p class="form-disclaimer form-disclaimer-warning studio-inline-notice" data-studio-ref="intake-warning" role="status" data-presence data-presence-atomic hidden></p>`
});

export { STUDIO_ATTACHMENT_MODAL, STUDIO_ATTACHMENT_TABS, studioAttachmentDefinition };
