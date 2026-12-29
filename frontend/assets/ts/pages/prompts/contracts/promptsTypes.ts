/* SoAI - Prompts page types [frontend/assets/ts/pages/prompts/contracts/promptsTypes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PromptBatchDeleteResponse, PromptRequest, PromptResponse } from '@core/api/contracts/promptContracts.ts';

export interface PromptsApiClient {
    list: () => Promise<PromptResponse[]>;
    create: (data: PromptRequest) => Promise<PromptResponse>;
    get: (id: string) => Promise<PromptResponse>;
    update: (id: string, data: PromptRequest) => Promise<PromptResponse>;
    delete: (id: string) => Promise<void>;
    batchDelete: (ids: string[]) => Promise<PromptBatchDeleteResponse>;
}
