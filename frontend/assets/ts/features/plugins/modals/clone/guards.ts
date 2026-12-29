/* SoAI - Plugins feature clone validation [frontend/assets/ts/features/plugins/modals/clone/guards.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { OperationProgressReporter } from '@core/operationprogress/types.ts';
import { hasFunctionProperty, isPlainObject } from '@core/typeGuards.ts';

const isCloneProgressReporter = <T>(value: T): value is T & OperationProgressReporter => isPlainObject(value) && hasFunctionProperty(value, 'update') && hasFunctionProperty(value, 'remove') && hasFunctionProperty(value, 'clear') && hasFunctionProperty(value, 'destroy') && hasFunctionProperty(value, 'hasActiveOperations');

export { isCloneProgressReporter };
