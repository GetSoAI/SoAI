/* SoAI - Shared frontend stream types [frontend/assets/ts/core/streamTypes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';

export type ResourceListener<T = JsonValue | null | undefined> = (snapshot: T) => void;
