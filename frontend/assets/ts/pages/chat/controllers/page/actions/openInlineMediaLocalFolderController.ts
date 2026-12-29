/* SoAI - Chat inline media local folder open controller [frontend/assets/ts/pages/chat/controllers/page/actions/openInlineMediaLocalFolderController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { InlineMediaLocalFolderTarget } from '@pages/chat/controllers/actionhandlers/core/contracts.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';

interface OpenInlineMediaLocalFolderHost {
    readonly owner: PresentationOwner;
    navigateWithQuery(page: string, query: Record<string, string>): void | Promise<void>;
}

const openInlineMediaLocalFolder = async (host: OpenInlineMediaLocalFolderHost, target: InlineMediaLocalFolderTarget): Promise<void> => {
    if (windowIdentity.isDetachedContext()) return;
    const folderPath = toTrimmedString(target instanceof HTMLElement ? (target.dataset['inlineMediaFolderPath'] ?? '') : target.folderPath);
    if (!folderPath) {
        throw new Error('Inline local folder action requires data-inline-media-folder-path');
    }
    const displayPath = toTrimmedString(target instanceof HTMLElement ? (target.dataset['inlineMediaFolderLabel'] ?? folderPath) : target.displayPath) || folderPath;
    const confirmed = await requireDialogsService().showLocalFolderOpenModal({ owner: host.owner, path: displayPath });
    if (!confirmed || (!(target instanceof HTMLElement) && !target.isCurrent())) {
        return;
    }
    await host.navigateWithQuery('fileExplorer', { path: folderPath });
};

export { openInlineMediaLocalFolder };
export type { OpenInlineMediaLocalFolderHost };
