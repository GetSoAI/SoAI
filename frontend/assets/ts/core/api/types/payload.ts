/* SoAI - Shared API payload [frontend/assets/ts/core/api/types/payload.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { BufferedApiResponse } from '@core/api/bufferedResponse.ts';
import { type JsonValue } from '@core/types/jsonValues.ts';

type ApiResponsePayload = JsonValue | string | Blob | Response | BufferedApiResponse | undefined | void;
export type { ApiResponsePayload };
