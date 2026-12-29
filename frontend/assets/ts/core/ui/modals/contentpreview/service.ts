/* SoAI - Unified content preview modal service [frontend/assets/ts/core/ui/modals/contentpreview/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileSharePreparer } from '@core/api/endpoints/fileShares.ts';
import { CONTENT_PREVIEW_SERVICE_ID } from '@core/ui/modals/contentpreview/constants.ts';
import type { ContentPreviewImageEditAccess } from '@core/ui/modals/contentpreview/imageEditMenu.ts';
import { createContentPreviewModalRuntime } from '@core/ui/modals/contentpreview/modalRuntime.ts';
import { isContentPreviewServiceApi, type ContentPreviewServiceApi } from '@core/ui/modals/contentpreview/serviceApi.ts';
import { getServiceContainer } from '@core/serviceContainer.ts';

const requireContentPreviewModalService = (): ContentPreviewServiceApi => {
    const candidate = getServiceContainer().get(CONTENT_PREVIEW_SERVICE_ID);
    if (!isContentPreviewServiceApi(candidate)) {
        throw new Error(`${CONTENT_PREVIEW_SERVICE_ID} service does not match ContentPreviewServiceApi`);
    }
    return candidate;
};

const createContentPreviewModalService = (prepareShare: FileSharePreparer, imageEditAccess: ContentPreviewImageEditAccess): ContentPreviewServiceApi => createContentPreviewModalRuntime(prepareShare, imageEditAccess);

export { createContentPreviewModalService, requireContentPreviewModalService };
