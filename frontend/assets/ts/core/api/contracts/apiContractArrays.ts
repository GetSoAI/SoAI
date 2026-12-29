/* SoAI - Indexed array decoding at the API contract boundary [frontend/assets/ts/core/api/contracts/apiContractArrays.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiResponsePayload } from '@core/api/types/payload.ts';

const requireApiContractArray = (value: ApiResponsePayload, label: string): readonly ApiResponsePayload[] => {
    if (!Array.isArray(value)) throw new TypeError(`${label} must be an array`);
    return value;
};

const decodeApiContractArray = <Entry>(value: ApiResponsePayload, label: string, decodeEntry: (entry: ApiResponsePayload, label: string) => Entry): Entry[] => requireApiContractArray(value, label).map((entry, index) => decodeEntry(entry, `${label}[${String(index)}]`));

const copyApiContractArray = (value: ApiResponsePayload, label: string): ApiResponsePayload[] => [...requireApiContractArray(value, label)];

export { copyApiContractArray, decodeApiContractArray };
