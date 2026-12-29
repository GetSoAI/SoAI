/* SoAI - Shared UI service API [frontend/assets/ts/core/ui/modals/contentpreview/serviceApi.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';
import { hasFunctionProperty, isObject } from '@core/typeGuards.ts';
import type { ContentPreviewImageNavigationDirection, ContentPreviewMediaRequest, ContentPreviewTextDraftSnapshot, ContentPreviewOpenRequest } from '@core/ui/modals/contentpreview/types.ts';

type ContentPreviewServiceApi = {
    beginOpen: (owner: PresentationOwner) => LifecycleRun | null;
    finishOpen: (run: LifecycleRun) => void;
    open: (request: ContentPreviewOpenRequest, run?: LifecycleRun) => void;
    completeImageNavigation: (request: ContentPreviewMediaRequest, direction: ContentPreviewImageNavigationDirection) => Promise<boolean>;
    close: (source?: { owner: PresentationOwner; downloadUrl: string }) => void;
    isOpen: () => boolean;
    isEditing: () => boolean;
    enterEditMode: () => void;
    exitEditMode: () => void;
    hasTextDraftChanges: () => boolean;
    getTextDraftSnapshot: () => ContentPreviewTextDraftSnapshot | null;
    requestSave: () => Promise<void>;
    setTextSelectedColor: (color: string | null) => void;
};

const isContentPreviewServiceApi = <T>(value: T): value is T & ContentPreviewServiceApi => {
    if (!isObject(value)) {
        return false;
    }
    return hasFunctionProperty(value, 'beginOpen') && hasFunctionProperty(value, 'finishOpen') && hasFunctionProperty(value, 'open') && hasFunctionProperty(value, 'completeImageNavigation') && hasFunctionProperty(value, 'close') && hasFunctionProperty(value, 'isOpen') && hasFunctionProperty(value, 'isEditing') && hasFunctionProperty(value, 'enterEditMode') && hasFunctionProperty(value, 'exitEditMode') && hasFunctionProperty(value, 'hasTextDraftChanges') && hasFunctionProperty(value, 'getTextDraftSnapshot') && hasFunctionProperty(value, 'requestSave') && hasFunctionProperty(value, 'setTextSelectedColor');
};

export { isContentPreviewServiceApi };
export type { ContentPreviewServiceApi };
