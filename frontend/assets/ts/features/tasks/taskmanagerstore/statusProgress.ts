/* SoAI - Tasks feature status progress [frontend/assets/ts/features/tasks/taskmanagerstore/statusProgress.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isString } from '@core/typeGuards.ts';
import { ACTIVE_STATUSES, PERSISTENT_STATUS } from '@features/tasks/taskmanagerstore/constants.ts';

const isActiveStatus = (status: string | null | undefined, normalizeStatus: (status: string | null | undefined) => string): boolean => ACTIVE_STATUSES.has(isString(status) ? normalizeStatus(status) : '');

const isPersistentStatus = (status: string | null | undefined, normalizeStatus: (status: string | null | undefined) => string): boolean => normalizeStatus(status) === PERSISTENT_STATUS;

export { isActiveStatus, isPersistentStatus };
