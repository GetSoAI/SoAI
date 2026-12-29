/* SoAI - Studio WebUI access requirements [frontend/assets/ts/core/studio/access.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { canConfigureModels } from '@core/models/pageActions.ts';

const STUDIO_READ_ACTIONS: readonly string[] = ['OPENAI_API', 'MODEL_READ'];
const STUDIO_RENAME_ACTIONS: readonly string[] = [...STUDIO_READ_ACTIONS, 'TASK_MANAGEMENT'];
const STUDIO_WRITE_ACTIONS: readonly string[] = [...STUDIO_RENAME_ACTIONS, 'FILE_EXPLORER_WRITE'];

const studioAccess = (grantedActions: ReadonlySet<string>) => ({
    manage: grantedActions.has('PLUGIN_ADMIN') && grantedActions.has('MODEL_ADMIN'),
    configureModels: canConfigureModels(grantedActions),
    receiveNotifications: grantedActions.has('NOTIFICATIONS') && STUDIO_READ_ACTIONS.every((action) => grantedActions.has(action)),
    rename: STUDIO_RENAME_ACTIONS.every((action) => grantedActions.has(action)),
    submit: STUDIO_WRITE_ACTIONS.every((action) => grantedActions.has(action)),
    readFiles: grantedActions.has('FILE_EXPLORER_READ')
});

type StudioAccess = Readonly<ReturnType<typeof studioAccess>>;
const NO_STUDIO_ACCESS: StudioAccess = Object.freeze(studioAccess(new Set()));

export { NO_STUDIO_ACCESS, STUDIO_READ_ACTIONS, studioAccess };
export type { StudioAccess };
