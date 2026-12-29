/* SoAI - Studio session state surviving page navigation [frontend/assets/ts/pages/studio/state/studioSession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { registerBeforeUnloadPrompt } from '@core/navigationGuards.ts';
import { isFiniteNumber, isString } from '@core/typeGuards.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { isStudioDeliveryFormat } from '@core/studio/deliveryEncoding.ts';
import type { WebuiUser } from '@core/api/contracts/webuiUserContracts.ts';
import type { OptionalStorageRecords } from '@core/storage/service/types.ts';
import { isStudioNoisePercent, STUDIO_DEFAULT_NOISE_PERCENT } from '@core/studio/noise.ts';
import { isStudioSeedMode, STUDIO_DEFAULT_SEED_MODE } from '@core/studio/seedModes.ts';
import { NO_STUDIO_ACCESS } from '@core/studio/access.ts';
import { readStudioResults, studioResultsStorageKey, STUDIO_RESULTS_LIMIT, STUDIO_RESULTS_RECORD_LIMIT } from '@pages/studio/state/resultsSession.ts';
import { stageFromRecord, stageToRecord } from '@pages/studio/state/stageBatchState.ts';
import { releaseUnusedDraftSources, studioDraftSources } from '@pages/studio/services/draftMediaDomain.ts';
import { StudioOutputMedia } from '@pages/studio/services/outputMediaManager.ts';
import { isStudioMode, type StudioDraft, type StudioDraftSizing, type StudioHistoryFilters, type StudioHistoryLayout, type StudioHistoryState, type StudioJob, type StudioMode, type StudioOutputChoice, type StudioPreferences, type StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { DEFAULT_STUDIO_PREFERENCES } from '@pages/studio/state/preferencesState.ts';
import type { StudioMutationReceipt } from '@pages/studio/state/mutationReceiptsState.ts';

const createEditSizing = (): StudioDraft['editSizing'] => ({ sizeKey: null, custom: { width: 1024, height: 1024 }, output: { mode: 'original' }, upscalerId: null });

const createStudioDraft = (): StudioDraft => ({
    prompt: '',
    translate: false,
    translateModel: null,
    modelId: null,
    rememberedModelId: null,
    sizeKey: null,
    custom: { width: 1024, height: 1024 },
    output: { mode: 'native' },
    editSizing: createEditSizing(),
    outputOpen: false,
    upscalerId: null,
    count: 1,
    countCustom: false,
    overrides: {},
    negative: '',
    noisePercent: STUDIO_DEFAULT_NOISE_PERCENT,
    seedMode: STUDIO_DEFAULT_SEED_MODE,
    seed: '',
    references: [],
    mask: null,
    maskNeedsReplacement: false,
    upscale: { modelId: null, chosen: false, factor: null, target: null, source: null }
});

const STUDIO_COMPOSER_RECORD_LIMIT = 262144;
const studioComposerStorageKey = (owner: string): string => `soai.studio.composer.${encodeURIComponent(owner)}`;
const recoveredComposerStorageKey = (owner: string): string => `soai.studio.composer.recovery.${encodeURIComponent(owner)}`;
type ComposerRecovery = 'unreadable' | 'unavailable';

const encodeDimensions = ({ width, height }: StudioDraftSizing['custom']): JsonObject => ({ width: isFiniteNumber(width) ? width : null, height: isFiniteNumber(height) ? height : null });

const decodeDimensions = (value: JsonValue | undefined): StudioDraftSizing['custom'] | null => {
    if (!isJsonObject(value)) return null;
    const { width, height } = value;
    if ((width !== null && !isFiniteNumber(width)) || (height !== null && !isFiniteNumber(height))) return null;
    return { width: width ?? Number.NaN, height: height ?? Number.NaN };
};

const encodeSizing = ({ sizeKey, custom, output, upscalerId }: StudioDraftSizing): JsonObject => ({
    sizeKey,
    custom: encodeDimensions(custom),
    output: output.mode === 'custom' ? { mode: output.mode, ...encodeDimensions(output), ...(output.aspect === undefined ? {} : { aspect: output.aspect }) } : { mode: output.mode },
    upscalerId
});

const decodeOutputChoice = (value: JsonValue | undefined): StudioOutputChoice | null => {
    if (!isJsonObject(value)) return null;
    const { mode, aspect } = value;
    if (mode === 'native' || mode === 'original') return { mode };
    const size = decodeDimensions(value);
    if (mode !== 'custom' || size === null || (aspect !== undefined && aspect !== 'native' && aspect !== 'original')) return null;
    return { mode, ...size, ...(aspect === undefined ? {} : { aspect }) };
};

const decodeSizing = (value: JsonValue | undefined): StudioDraftSizing | null => {
    if (!isJsonObject(value)) return null;
    const { sizeKey, upscalerId } = value;
    const custom = decodeDimensions(value['custom']);
    const output = decodeOutputChoice(value['output']);
    if ((sizeKey !== null && !isString(sizeKey)) || (upscalerId !== null && !isString(upscalerId)) || custom === null || output === null) return null;
    return { sizeKey, custom, output, upscalerId };
};

const encodeComposer = ({ draft, mode, advancedOpen, preferences }: StudioSessionState): JsonObject => {
    const { prompt, negative, noisePercent, seedMode, seed, translate, translateModel, modelId, rememberedModelId, count, countCustom, outputOpen, overrides, editSizing, upscale } = draft;
    return {
        version: 1,
        mode: preferences.rememberMode ? mode : null,
        advancedOpen,
        prompt,
        negative,
        noisePercent,
        seedMode,
        seed,
        translate,
        translateModel,
        modelId,
        rememberedModelId,
        count: isFiniteNumber(count) ? count : null,
        countCustom,
        outputOpen,
        maskNeedsReplacement: draft.maskNeedsReplacement || draft.mask !== null,
        overrides,
        createSizing: encodeSizing(draft),
        editSizing: encodeSizing(editSizing),
        upscale: { modelId: upscale.modelId, chosen: upscale.chosen, factor: upscale.factor, target: upscale.target === null ? null : encodeDimensions(upscale.target) }
    };
};

const restoreComposer = (state: StudioSessionState, value: JsonValue): boolean => {
    if (!isJsonObject(value) || value['version'] !== 1) return false;
    const { mode, advancedOpen, prompt, negative, noisePercent, deliveryFormat, seedMode, seed, translate, translateModel, modelId, rememberedModelId, count, countCustom, outputOpen, maskNeedsReplacement, overrides, upscale } = value;
    const createSizing = decodeSizing(value['createSizing']);
    const editSizing = decodeSizing(value['editSizing']);
    if ((mode !== null && !isStudioMode(mode)) || typeof advancedOpen !== 'boolean' || typeof prompt !== 'string' || typeof negative !== 'string' || typeof seed !== 'string' || typeof translate !== 'boolean' || typeof countCustom !== 'boolean' || typeof outputOpen !== 'boolean' || typeof maskNeedsReplacement !== 'boolean') return false;
    if (!isStudioSeedMode(seedMode) || (noisePercent !== undefined && !isStudioNoisePercent(noisePercent))) return false;
    if (deliveryFormat !== undefined && !isStudioDeliveryFormat(deliveryFormat)) return false;
    if ((count !== null && !isFiniteNumber(count)) || (translateModel !== null && !isString(translateModel)) || (modelId !== null && !isString(modelId)) || (rememberedModelId !== null && !isString(rememberedModelId))) return false;
    if (createSizing === null || editSizing === null || !isJsonObject(overrides) || !isJsonObject(upscale)) return false;
    const savedOverrides: [string, number][] = [];
    for (const [role, amount] of Object.entries(overrides)) {
        if (!isFiniteNumber(amount)) return false;
        savedOverrides.push([role, amount]);
    }
    const { modelId: upscaleModel, chosen, factor } = upscale;
    const target = decodeDimensions(upscale['target']);
    if ((upscaleModel !== null && !isString(upscaleModel)) || typeof chosen !== 'boolean' || (factor !== null && !isFiniteNumber(factor)) || (upscale['target'] !== null && target === null)) return false;
    Object.assign(state.draft, createSizing, { editSizing: editSizing.output.mode === 'custom' ? { ...editSizing, output: { mode: 'original' } } : editSizing, prompt, negative, noisePercent: noisePercent ?? 0, seedMode, seed, translate, translateModel, modelId, rememberedModelId, count: count ?? Number.NaN, countCustom, outputOpen, maskNeedsReplacement, overrides: Object.fromEntries(savedOverrides), upscale: { modelId: upscaleModel, chosen, factor, target, source: null } });
    if (mode !== null && state.preferences.rememberMode) state.mode = mode;
    state.advancedOpen = advancedOpen;
    return true;
};

const createHistoryFilters = (): StudioHistoryFilters => ({ operation: '', status: '', source: '' });

const createHistoryState = (): StudioHistoryState => ({ ids: [], cursor: null, status: 'idle', error: null, loaded: false, total: null, query: '', shownQuery: '', filters: createHistoryFilters(), shownFilters: createHistoryFilters(), refreshFromStart: false });

const createStudioSessionState = (historyLayout: StudioHistoryLayout, mode: StudioMode): StudioSessionState => ({
    catalog: null,
    catalogStatus: 'loading',
    access: NO_STUDIO_ACCESS,
    translationStatus: 'loading',
    mode,
    draft: createStudioDraft(),
    draftSequence: new SequenceToken(),
    seedSequence: new SequenceToken(),
    intakeSequence: new SequenceToken(),
    advancedOpen: false,
    view: 'results',
    viewScroll: {},
    historyLayout,
    jobs: new Map<string, StudioJob>(),
    stage: [],
    history: createHistoryState(),
    preferences: DEFAULT_STUDIO_PREFERENCES,
    preferencesCorrupt: false
});

const beginStudioImageHandoff = (state: StudioSessionState): (() => boolean) => {
    const selection = state.intakeSequence.next();
    const draft = state.draftSequence.next();
    return () => state.intakeSequence.isActive(selection) && state.draftSequence.isActive(draft);
};

const changeStudioMode = (state: StudioSessionState, mode: StudioMode): void => {
    if (state.mode === mode) return;
    state.intakeSequence.invalidate();
    state.draftSequence.invalidate();
    state.mode = mode;
};

const studioSessionOwner = (user: Pick<WebuiUser, 'id'> | null): string => String(user?.id ?? 'anonymous');

class StudioSession {
    readonly #storage: OptionalStorageRecords;
    #persisted: string | null = null;
    #storageAvailable = true;
    #composerKey: string | null = null;
    #composerRecovery: ComposerRecovery | null = null;
    #stopComposerProtection: (() => void) | null = null;

    constructor(storage: OptionalStorageRecords) {
        this.#storage = storage;
    }

    readonly media = new StudioOutputMedia();
    readonly pendingMutations = new Map<string, StudioMutationReceipt>();
    #state: StudioSessionState | null = null;
    #owner: string | null = null;
    #lifetime = new AbortController();

    get signal(): AbortSignal {
        return this.#lifetime.signal;
    }

    state(owner: string, historyLayout: () => StudioHistoryLayout, initialMode: () => StudioMode, preferences: StudioPreferences = DEFAULT_STUDIO_PREFERENCES, lastModel: string | null = null): StudioSessionState {
        if (this.#state === null || this.#owner !== owner) {
            this.retain(owner);
            this.#owner = owner;
            this.#state = createStudioSessionState(historyLayout(), initialMode());
            this.#storageAvailable = owner !== 'anonymous';
            this.#persisted = null;
            if (!this.#storageAvailable) return this.#state;
            this.#state.preferences = preferences;
            this.#loadComposer(this.#state, owner);
            if (this.#state.draft.modelId === null) this.#state.draft.rememberedModelId ??= lastModel;
            const stored = this.#storage.readOptionalRecord('sessionStorage', studioResultsStorageKey(owner), STUDIO_RESULTS_RECORD_LIMIT);
            if (stored.type === 'value') {
                const record = readStudioResults(stored.value);
                if (record === null) this.#storageAvailable = false;
                else {
                    this.#state.view = record.view;
                    this.#state.stage = stageFromRecord(record.tasks, record.batches);
                    this.#persisted = JSON.stringify(record);
                }
            } else if (stored.type !== 'missing') {
                this.#storageAvailable = false;
            }
        }
        return this.#state;
    }

    get composerRecovery(): ComposerRecovery | null {
        return this.#composerRecovery;
    }

    #loadComposer(state: StudioSessionState, owner: string): void {
        const recoveredKey = recoveredComposerStorageKey(owner);
        const recovered = this.#storage.readOptionalRecord('sessionStorage', recoveredKey, STUDIO_COMPOSER_RECORD_LIMIT);
        if (recovered.type !== 'missing') {
            if (recovered.type === 'value' && restoreComposer(state, recovered.value)) this.#composerKey = recoveredKey;
            else this.#composerRecovery = 'unavailable';
            return;
        }
        const key = studioComposerStorageKey(owner);
        const record = this.#storage.readOptionalRecord('sessionStorage', key, STUDIO_COMPOSER_RECORD_LIMIT);
        if (record.type === 'missing' || (record.type === 'value' && restoreComposer(state, record.value))) this.#composerKey = key;
        else this.#composerRecovery = record.type === 'unavailable' ? 'unavailable' : 'unreadable';
    }

    recoverComposer(state: StudioSessionState, isCurrent: () => boolean): boolean {
        const owner = this.#owner;
        if (this.#composerRecovery !== 'unreadable' || state !== this.#state || owner === null || !isCurrent()) return false;
        const key = recoveredComposerStorageKey(owner);
        const canWrite = (): boolean => state === this.#state && owner === this.#owner && isCurrent() && this.#storage.readOptionalRecord('sessionStorage', key, STUDIO_COMPOSER_RECORD_LIMIT).type === 'missing';
        if (this.#storage.writeOptionalRecord('sessionStorage', key, encodeComposer(state), STUDIO_COMPOSER_RECORD_LIMIT, canWrite).type !== 'written') return false;
        this.#composerKey = key;
        this.#composerRecovery = null;
        return true;
    }

    protectComposer(scope: Window | null): void {
        if (scope === null || this.#stopComposerProtection !== null) return;
        const save = (): void => {
            this.#saveComposer();
        };
        const stopPrompt = registerBeforeUnloadPrompt({
            scope,
            getMessage: () => i18n.t('common.unsavedChanges'),
            hasUnsavedChanges: () => {
                const saved = this.#saveComposer();
                const state = this.#state;
                if (state === null) return false;
                const { draft } = state;
                return studioDraftSources(draft).length !== 0 || draft.mask !== null || (!saved && (state.draftSequence.value !== 0 || draft.prompt !== '' || draft.negative !== '' || draft.seed !== ''));
            }
        });
        const saveWhenHidden = (): void => {
            if (scope.document.visibilityState === 'hidden') save();
        };
        scope.addEventListener('pagehide', save);
        scope.document.addEventListener('visibilitychange', saveWhenHidden);
        this.#stopComposerProtection = () => {
            stopPrompt();
            scope.removeEventListener('pagehide', save);
            scope.document.removeEventListener('visibilitychange', saveWhenHidden);
        };
    }

    #saveComposer(): boolean {
        const state = this.#state;
        const owner = this.#owner;
        const key = this.#composerKey;
        if (state === null || owner === null || key === null) return false;
        return this.#storage.writeOptionalRecord('sessionStorage', key, encodeComposer(state), STUDIO_COMPOSER_RECORD_LIMIT, () => state === this.#state && owner === this.#owner).type === 'written';
    }

    retain(owner: string): void {
        if (this.#owner !== null && this.#owner !== owner) this.release();
    }

    release(): void {
        this.#stopComposerProtection?.();
        this.#stopComposerProtection = null;
        this.#composerKey = null;
        this.#composerRecovery = null;
        this.#lifetime.abort();
        this.#lifetime = new AbortController();
        if (this.#state !== null) releaseUnusedDraftSources(this.#state.draft, createStudioDraft());
        this.media.clear();
        this.pendingMutations.clear();
        this.#state = null;
        this.#owner = null;
        this.#persisted = null;
        this.#storageAvailable = true;
    }

    saveResults(state: StudioSessionState, isCurrent: () => boolean = () => true): boolean {
        const owner = this.#owner;
        if (!isCurrent() || state !== this.#state || owner === null || owner === 'anonymous') return true;
        if (!this.#storageAvailable) return false;
        const record = { version: 1, view: state.view, ...stageToRecord(state.stage, STUDIO_RESULTS_LIMIT) };
        const serialized = JSON.stringify(record);
        if (serialized === this.#persisted) return true;
        const written = this.#storage.writeOptionalRecord('sessionStorage', studioResultsStorageKey(owner), record, STUDIO_RESULTS_RECORD_LIMIT, () => isCurrent() && state === this.#state && owner === this.#owner);
        if (written.type === 'written') this.#persisted = serialized;
        return written.type === 'written' || written.type === 'superseded';
    }
}

export { beginStudioImageHandoff, changeStudioMode, createEditSizing, createStudioDraft, StudioSession, studioComposerStorageKey, studioSessionOwner };

export type { ComposerRecovery };
