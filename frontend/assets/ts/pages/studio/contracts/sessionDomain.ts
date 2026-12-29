/* SoAI - Studio session draft and job types [frontend/assets/ts/pages/studio/contracts/sessionDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioSeedMode } from '@core/studio/seedModes.ts';
import type { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import type { StudioImageBackdrop } from '@core/api/contracts/studioPresetContracts.ts';
import type { StudioInferenceProgress } from '@core/api/contracts/studioInferenceProgress.ts';
import type { StudioOutputEncoding } from '@core/studio/deliveryEncoding.ts';
import type { StudioImageRequest, StudioOperation, StudioOutput, StudioOutputReference, StudioTaskDetail, StudioTaskSummary } from '@core/api/contracts/studioContracts.ts';
import type { MaskOperation } from '@pages/studio/contracts/imageInputDomain.ts';
import type { StudioAccess } from '@core/studio/access.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import type { StudioCatalog } from '@pages/studio/contracts/catalogDomain.ts';

export type StudioMode = 'create' | 'edit' | 'upscale';
export type StudioView = 'results' | 'history' | 'tasks';
export type StudioHistoryLayout = 'list' | 'cards';
export type StudioUploadState = 'uploading' | 'ready' | 'failed' | 'unconfirmed';

export interface StudioImageSource {
    id: string;
    name: string;
    src: string;
    width: number;
    height: number;
    path: string | null;
    sha256: string | null;
    sourceOutput: StudioOutputReference | null;
    upload: StudioUploadState;
    file: File | null;
    preview?: Blob;
}

export interface StudioMask {
    overlay: string;
    operations: readonly MaskOperation[];
    blob: Blob;
    percent: number;
    path: string | null;
    upload: StudioUploadState;
}

export interface StudioUpscaleDraft {
    modelId: string | null;
    chosen: boolean;
    factor: number | null;
    target: { width: number; height: number } | null;
    source: StudioImageSource | null;
}

export type StudioOutputChoice = { mode: 'native' } | { mode: 'original' } | { mode: 'custom'; width: number; height: number; aspect?: 'native' | 'original' };

export interface StudioDraftSizing {
    sizeKey: string | null;
    custom: { width: number; height: number };
    output: StudioOutputChoice;
    upscalerId: string | null;
}

export interface StudioDraft extends StudioDraftSizing {
    prompt: string;
    translate: boolean;
    translateModel: string | null;
    modelId: string | null;
    rememberedModelId: string | null;
    editSizing: StudioDraftSizing;
    outputOpen: boolean;
    count: number;
    countCustom: boolean;
    overrides: Record<string, number>;
    negative: string;
    noisePercent: number;
    seedMode: StudioSeedMode;
    seed: string;
    references: StudioImageSource[];
    mask: StudioMask | null;
    maskNeedsReplacement: boolean;
    upscale: StudioUpscaleDraft;
}

export type StudioSubmittedDraft = Omit<StudioDraft, 'mask'>;

export interface StudioFailure {
    code: string;
    message: string;
    parameter?: string | null;
    details?: JsonObject | null;
}

export interface StudioJobSource {
    src: string;
    label: string;
    width: number;
    height: number;
}

export interface StudioJobLocal {
    phase: 'submitting' | 'checking' | null;
    error: StudioFailure | null;
    operation: StudioOperation;
    prompt: string | null;
    usedPrompt: string | null;
    translatedWith: string | null;
    modelId: string;
    count: number;
    width: number | null;
    height: number | null;
    source: StudioJobSource | null;
    factor: number | null;
    masked: boolean;
    fromChat: boolean;
    request: StudioImageRequest;
    draft: StudioSubmittedDraft | null;
    mode: StudioMode;
    readonly submittedAt: number;
    settledAt: number | null;
}

type StudioSubmissionInput = Omit<StudioJobLocal, 'phase' | 'error' | 'operation' | 'modelId' | 'fromChat' | 'submittedAt' | 'settledAt'>;

export interface StudioJob {
    key: string;
    taskId: string | null;
    task: StudioTaskSummary | null;
    detail: StudioTaskDetail | null;
    local: StudioJobLocal | null;
    outputAfter: number;
    nextOutput: number | null;
    pagedOutputs: StudioOutput[] | null;
    recoveryFailed: boolean;
    inferenceProgress?: StudioInferenceProgress;
}

export interface StudioOutputPageState {
    readonly outputAfter: number;
    readonly pagedOutputs: StudioOutput[] | null;
    readonly nextOutput: number | null;
}

export interface StudioStageBatch {
    readonly key: string;
    readonly outputIndex?: number;
    jobs: string[];
}

export interface StudioHistoryFilters {
    operation: string;
    status: string;
    source: string;
}

export interface StudioHistoryError {
    readonly message: string;
    readonly retryable: boolean;
}

export interface StudioHistoryState {
    ids: string[];
    cursor: string | null;
    status: 'idle' | 'loading' | 'error';
    error: StudioHistoryError | null;
    loaded: boolean;
    total: number | null;
    query: string;
    shownQuery: string;
    filters: StudioHistoryFilters;
    shownFilters: StudioHistoryFilters;
    refreshFromStart: boolean;
}

export type StudioPreferences = Readonly<{
    imageBackdrop: StudioImageBackdrop;
    showUpscaleOriginals: boolean;
    enterGenerates: boolean;
    rememberMode: boolean;
    showClearButton: boolean;
    outputEncoding: StudioOutputEncoding;
}>;

export interface StudioSessionState {
    catalog: StudioCatalog | null;
    catalogStatus: 'loading' | 'ready' | 'error';
    access: StudioAccess;
    translationStatus: 'loading' | 'ready' | 'error';
    mode: StudioMode;
    draft: StudioDraft;
    readonly draftSequence: SequenceToken;
    readonly seedSequence: SequenceToken;
    readonly intakeSequence: SequenceToken;
    advancedOpen: boolean;
    view: StudioView;
    viewScroll: Partial<Record<StudioView, number>>;
    historyLayout: StudioHistoryLayout;
    jobs: Map<string, StudioJob>;
    stage: StudioStageBatch[];
    history: StudioHistoryState;
    preferences: StudioPreferences;
    preferencesCorrupt: boolean;
}

const STUDIO_MODES: readonly StudioMode[] = ['create', 'edit', 'upscale'];
const STUDIO_VIEWS: readonly StudioView[] = ['results', 'history', 'tasks'];

const isStudioMode = (value: JsonValue | undefined): value is StudioMode => STUDIO_MODES.some((mode) => mode === value);
const isStudioView = (value: JsonValue | undefined): value is StudioView => STUDIO_VIEWS.some((view) => view === value);

const sizingFor = (draft: StudioDraft, mode: StudioMode): StudioDraftSizing => (mode === 'edit' ? draft.editSizing : draft);

export type { StudioSubmissionInput };
export { sizingFor, isStudioMode, isStudioView, STUDIO_MODES, STUDIO_VIEWS };
