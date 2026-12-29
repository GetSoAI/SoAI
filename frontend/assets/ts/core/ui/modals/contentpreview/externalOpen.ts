/* SoAI - Shared UI external open [frontend/assets/ts/core/ui/modals/contentpreview/externalOpen.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { getLocation } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import type { ContentPreviewExternalOpenBehavior, ContentPreviewScope } from '@core/ui/modals/contentpreview/types.ts';

const maybeConfirmExternalOpen = async (inputArguments: { owner: PresentationOwner; scope: ContentPreviewScope; behavior: ContentPreviewExternalOpenBehavior; url: string }): Promise<boolean> => {
    const { owner, scope, behavior, url } = inputArguments;
    const location = getLocation();
    let resolved: URL;
    try {
        resolved = new URL(url, location.origin);
    } catch (error) {
        errorHandler.debug('ContentPreviewModal', 'Failed to parse external open URL', ensureError(error));
        return false;
    }
    const webLink = resolved.protocol === 'https:' || resolved.protocol === 'http:';
    if (behavior !== 'alwaysConfirm' && (resolved.origin === location.origin || (behavior === 'neverConfirm' && !webLink))) return true;
    const dialogs = requireDialogsService();
    const confirm = scope === 'chat' ? dialogs.showChatExternalLinkModal : dialogs.showExternalLinkModal;
    return await confirm({ owner, url: resolved.href });
};

export { maybeConfirmExternalOpen };
