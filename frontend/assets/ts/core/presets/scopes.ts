/* SoAI - Chat and Studio preset library scope bindings [frontend/assets/ts/core/presets/scopes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { STUDIO_PRESET_CONTRACTS, type StudioPresetSectionId } from '@core/api/contracts/studioPresetContracts.ts';
import { CHAT_PRESET_CONTRACTS, type ChatPresetSectionId } from '@core/api/contracts/webuiChatPresetContracts.ts';
import type { PresetContractCodec, PresetListResponse } from '@core/presets/contracts.ts';
import { createPresetLibraryInvalidation, type PresetLibraryInvalidation } from '@core/presets/libraryInvalidation.ts';
import { getStreamResources } from '@core/realtime/streammanager/public.ts';
import { CHAT_PRESETS, STUDIO_PRESETS } from '@core/realtime/streammanager/resources/ids.ts';

type PresetErrorStatus = 'name_conflict' | 'revision_conflict' | 'revision_exhausted' | 'limit_reached' | 'corrupt_record';

const PRESET_ERROR_STATUSES: readonly PresetErrorStatus[] = ['name_conflict', 'revision_conflict', 'revision_exhausted', 'limit_reached', 'corrupt_record'];

interface PresetLibraryScope<SectionId extends string> {
    readonly resource: typeof CHAT_PRESETS | typeof STUDIO_PRESETS;
    readonly contracts: PresetContractCodec<SectionId>;
    readonly invalidation: PresetLibraryInvalidation;
    readonly errorCodePrefix: 'chat_preset' | 'studio_preset';
    readLibrary(): PresetListResponse<SectionId> | null;
    readUpdatedAt(): number | null;
}

const resolvePresetErrorStatus = (scope: PresetLibraryScope<string>, code: string | null | undefined): PresetErrorStatus | null => PRESET_ERROR_STATUSES.find((status) => code === `${scope.errorCodePrefix}_${status}`) ?? null;

const CHAT_PRESET_SCOPE: PresetLibraryScope<ChatPresetSectionId> = Object.freeze({
    resource: CHAT_PRESETS,
    contracts: CHAT_PRESET_CONTRACTS,
    invalidation: createPresetLibraryInvalidation({ channelId: 'soai.webui.chat-presets', eventName: 'soai:webui:chat-presets-invalidated', messageType: 'chat-presets-invalidated' }),
    errorCodePrefix: 'chat_preset',
    readLibrary: () => getStreamResources().getResource(CHAT_PRESETS),
    readUpdatedAt: () => getStreamResources().getResource(CHAT_PRESETS, { state: true })?.updatedAt ?? null
});

const STUDIO_PRESET_SCOPE: PresetLibraryScope<StudioPresetSectionId> = Object.freeze({
    resource: STUDIO_PRESETS,
    contracts: STUDIO_PRESET_CONTRACTS,
    invalidation: createPresetLibraryInvalidation({ channelId: 'soai.webui.studio-presets', eventName: 'soai:webui:studio-presets-invalidated', messageType: 'studio-presets-invalidated' }),
    errorCodePrefix: 'studio_preset',
    readLibrary: () => getStreamResources().getResource(STUDIO_PRESETS),
    readUpdatedAt: () => getStreamResources().getResource(STUDIO_PRESETS, { state: true })?.updatedAt ?? null
});

export { CHAT_PRESET_SCOPE, resolvePresetErrorStatus, STUDIO_PRESET_SCOPE };
export type { PresetErrorStatus, PresetLibraryScope };
