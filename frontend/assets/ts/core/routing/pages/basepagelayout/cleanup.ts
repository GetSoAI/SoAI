/* SoAI - Shared routing cleanup [frontend/assets/ts/core/routing/pages/basepagelayout/cleanup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { BasePageLayoutState } from '@core/routing/pages/basepagelayout/state.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';

const cleanupBasePageLayoutTransientState = (state: BasePageLayoutState): void => {
    const failures: Error[] = [];
    runCleanupStepCollectingFailure(() => state.tabs?.destroy?.(), failures);
    runCleanupStepCollectingFailure(() => state.ctaLinkDisposer?.(), failures);
    runCleanupStepCollectingFailure(() => state.pageActionsMenu?.dispose(), failures);
    state.tabs = null;
    state.ctaLinkDisposer = null;
    state.pageActionsMenu = null;
    throwCollectedCleanupFailures(failures);
};

export { cleanupBasePageLayoutTransientState };
