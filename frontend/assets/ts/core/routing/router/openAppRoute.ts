/* SoAI - App routes opened from the main window or from a detached one [frontend/assets/ts/core/routing/router/openAppRoute.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getLocation, getWindowOpen } from '@core/environment/public.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';

const openAppRoute = (hashRoute: string): void => {
    if (windowIdentity.isDetachedContext()) getWindowOpen()(`/${hashRoute}`, '_blank', 'noopener,noreferrer');
    else getLocation().assign(hashRoute);
};

export { openAppRoute };
