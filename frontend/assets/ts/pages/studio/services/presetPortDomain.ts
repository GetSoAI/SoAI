/* SoAI - Studio preset snapshot and application port [frontend/assets/ts/pages/studio/services/presetPortDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isStudioNoisePercent } from '@core/studio/noise.ts';
import { isStudioSeedMode } from '@core/studio/seedModes.ts';
import { STUDIO_PRESET_CONTRACTS, STUDIO_PRESET_SECTION_IDS, type StudioPresetSectionId, type StudioPresetSections } from '@core/api/contracts/studioPresetContracts.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PresetRecord } from '@core/presets/contracts.ts';
import type { PresetApplyResult, PresetConfigurationPort, PresetSectionChoice, PresetSnapshotResult } from '@core/presets/library/contracts.ts';
import { deepEqual } from '@core/primitives/equality.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { TUNABLE_ROLES } from '@pages/studio/contracts/catalogDomain.ts';
import { sizingFor, isStudioMode, type StudioDraft, type StudioMode, type StudioOutputChoice, type StudioPreferences, type StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { modelById, upscalers } from '@pages/studio/state/selectorsDomain.ts';
import { decodeStudioPreferences, serializeStudioPreferences, studioPreferenceFields } from '@pages/studio/state/preferencesState.ts';
import { createStudioDraft } from '@pages/studio/state/studioSession.ts';

const COMPOSER_SECTIONS: readonly StudioPresetSectionId[] = ['generation', 'prompt', 'upscale'];

interface StudioDisplayStage {
    read(): StudioPreferences;
    write(preferences: StudioPreferences): void;
    hasChanges(): boolean;
}

interface StudioPresetPortSources {
    readonly state: StudioSessionState;
    readonly display: StudioDisplayStage;
    replaceDraft(draft: StudioDraft, mode: StudioMode): void;
}

type ComposerSnapshot = { sections: StudioPresetSections; pruned: string[] };

const isUpscaler = (state: StudioSessionState, id: string): boolean => upscalers(state).some((model) => model.id === id);

const outputToJson = (output: StudioOutputChoice): JsonObject => (output.mode === 'custom' ? { mode: 'custom', width: output.width, height: output.height, ...(output.aspect === undefined ? {} : { aspect: output.aspect }) } : { mode: output.mode });

const outputFromJson = (value: JsonValue | undefined): StudioOutputChoice | null => {
    if (!isJsonObject(value)) return null;
    const { mode, width, height, aspect } = value;
    if (mode === 'native' || mode === 'original') return { mode };
    if (mode !== 'custom' || typeof width !== 'number' || typeof height !== 'number') return null;
    return aspect === 'native' || aspect === 'original' ? { mode, width, height, aspect } : { mode, width, height };
};

const snapshotComposer = (state: StudioSessionState, draft: StudioDraft, mode: StudioMode): ComposerSnapshot => {
    const pruned: string[] = [];
    const modelId = (id: string | null, valid: (candidate: string) => boolean, label: string): JsonObject => {
        if (id === null) return {};
        if (valid(id)) return { [label]: id };
        pruned.push(label);
        return {};
    };
    const overrides: JsonObject = {};
    for (const role of TUNABLE_ROLES) {
        const value = draft.overrides[role];
        if (value !== undefined) overrides[role] = value;
    }
    const sizing = sizingFor(draft, mode);
    const sizeKey = sizing.sizeKey ?? (mode === 'edit' ? 'automatic' : null);
    const generation: JsonObject = {
        mode,
        ...modelId(draft.modelId, (id) => modelById(state, id) !== null, 'model_id'),
        ...(sizeKey === null ? {} : { 'size_key': sizeKey }),
        'custom_width': sizing.custom.width,
        'custom_height': sizing.custom.height,
        output: outputToJson(sizing.output),
        ...modelId(sizing.upscalerId, (id) => isUpscaler(state, id), 'upscaler_id'),
        count: draft.count,
        'count_custom': draft.countCustom,
        overrides,
        'negative_prompt': draft.negative,
        'noise_percent': draft.noisePercent,
        'seed_mode': draft.seedMode,
        seed: draft.seed
    };
    const prompt: JsonObject = { prompt: draft.prompt, translate: draft.translate, ...(draft.translateModel === null ? {} : { 'translate_model': draft.translateModel }) };
    const upscale: JsonObject = {
        ...(draft.upscale.chosen ? modelId(draft.upscale.modelId, (id) => isUpscaler(state, id), 'model_id') : {}),
        ...(draft.upscale.factor === null ? {} : { factor: draft.upscale.factor }),
        ...(draft.upscale.target === null ? {} : { 'target_width': draft.upscale.target.width, 'target_height': draft.upscale.target.height })
    };
    return { sections: { generation, prompt, ...(Object.keys(upscale).length === 0 ? {} : { upscale }) }, pruned };
};

const applyComposer = (state: StudioSessionState, sections: StudioPresetSections, skipped: string[]): { draft: StudioDraft; mode: StudioMode } => {
    const current = state.draft;
    const draft: StudioDraft = { ...current, custom: { ...current.custom }, editSizing: { ...current.editSizing, custom: { ...current.editSizing.custom } }, overrides: { ...current.overrides }, references: [...current.references], upscale: { ...current.upscale } };
    let mode = state.mode;
    const model = (value: JsonValue | undefined, valid: (id: string) => boolean, label: string, assign: (id: string) => void): void => {
        if (typeof value !== 'string') return;
        if (valid(value)) assign(value);
        else skipped.push(label);
    };
    const generation = sections.generation;
    if (generation !== undefined) {
        if (isStudioMode(generation['mode'])) mode = generation['mode'];
        const sizing = sizingFor(draft, mode);
        model(
            generation['model_id'],
            (id) => modelById(state, id) !== null,
            'generation.model_id',
            (id) => (draft.modelId = id)
        );
        model(
            generation['upscaler_id'],
            (id) => isUpscaler(state, id),
            'generation.upscaler_id',
            (id) => (sizing.upscalerId = id)
        );
        const sizeKey = generation['size_key'];
        const width = generation['custom_width'];
        const height = generation['custom_height'];
        const count = generation['count'];
        const countCustom = generation['count_custom'];
        const negative = generation['negative_prompt'];
        const noisePercent = generation['noise_percent'];
        const seedMode = generation['seed_mode'];
        const seed = generation['seed'];
        const overrides = generation['overrides'];
        if (sizeKey === 'automatic') {
            if (mode === 'edit') sizing.sizeKey = null;
            else skipped.push('generation.size_key');
        } else if (typeof sizeKey === 'string') sizing.sizeKey = sizeKey;
        if (typeof width === 'number') sizing.custom.width = width;
        if (typeof height === 'number') sizing.custom.height = height;
        sizing.output = outputFromJson(generation['output']) ?? sizing.output;
        if (typeof count === 'number') draft.count = count;
        if (typeof countCustom === 'boolean') draft.countCustom = countCustom;
        if (typeof negative === 'string') draft.negative = negative;
        if (isStudioNoisePercent(noisePercent)) draft.noisePercent = noisePercent;
        if (isStudioSeedMode(seedMode)) draft.seedMode = seedMode;
        if (typeof seed === 'string') draft.seed = seed;
        if (isJsonObject(overrides)) {
            draft.overrides = {};
            for (const [role, value] of Object.entries(overrides)) if (typeof value === 'number') draft.overrides[role] = value;
        }
    }
    const prompt = sections.prompt;
    if (prompt !== undefined) {
        if (typeof prompt['prompt'] === 'string') draft.prompt = prompt['prompt'];
        if (typeof prompt['translate'] === 'boolean') draft.translate = prompt['translate'];
        if (typeof prompt['translate_model'] === 'string') draft.translateModel = prompt['translate_model'];
    }
    const upscale = sections.upscale;
    if (upscale !== undefined) {
        model(
            upscale['model_id'],
            (id) => isUpscaler(state, id),
            'upscale.model_id',
            (id) => Object.assign(draft.upscale, { modelId: id, chosen: true })
        );
        if (typeof upscale['factor'] === 'number') draft.upscale.factor = upscale['factor'];
        const width = upscale['target_width'];
        const height = upscale['target_height'];
        if (typeof width === 'number' && typeof height === 'number') draft.upscale.target = { width, height };
    }
    return { draft, mode };
};

const createStudioPresetPort = (sources: StudioPresetPortSources): PresetConfigurationPort<StudioPresetSectionId> => {
    const { state } = sources;
    const catalogReady = (): boolean => state.catalogStatus === 'ready' && state.catalog !== null;
    const sectionChoices = (): readonly PresetSectionChoice<StudioPresetSectionId>[] =>
        STUDIO_PRESET_SECTION_IDS.map((id) => {
            const hydrated = id === 'prompt' || id === 'display' || catalogReady();
            return { id, eligible: true, hydrated, reason: hydrated ? null : i18n.t('studio.presets.sectionUnavailable') };
        });
    return {
        sectionChoices,
        snapshot: (selected): PresetSnapshotResult<StudioPresetSectionId> => {
            try {
                const composer = snapshotComposer(state, state.draft, state.mode);
                const candidate: StudioPresetSections = { ...composer.sections, display: studioPreferenceFields(sources.display.read()) };
                const sections: StudioPresetSections = {};
                for (const choice of sectionChoices()) {
                    const section = candidate[choice.id];
                    if (selected.has(choice.id) && choice.hydrated && section !== undefined) sections[choice.id] = section;
                }
                if (Object.keys(sections).length === 0) return { status: 'invalid', message: i18n.t('studio.presets.sectionUnavailable') };
                return { status: 'ready', sections: STUDIO_PRESET_CONTRACTS.sections.decode(STUDIO_PRESET_CONTRACTS.sections.serialize(sections)), prunedValues: composer.pruned };
            } catch (error) {
                errorHandler.warn('StudioPresetLibrary', 'Preset snapshot validation failed', ensureError(error));
                return { status: 'invalid', message: i18n.t('presets.library.errors.failed') };
            }
        },
        apply: async (record: PresetRecord<StudioPresetSectionId>, isSessionActive): Promise<PresetApplyResult<StudioPresetSectionId> | null> => {
            if (!isSessionActive()) return null;
            const skipped: string[] = [];
            const applied: StudioPresetSectionId[] = [];
            let changed = false;
            if (COMPOSER_SECTIONS.some((id) => record.sections[id] !== undefined)) {
                const before = snapshotComposer(state, state.draft, state.mode).sections;
                const next = applyComposer(state, record.sections, skipped);
                if (!deepEqual(before, snapshotComposer(state, next.draft, next.mode).sections)) {
                    sources.replaceDraft(next.draft, next.mode);
                    changed = true;
                }
                applied.push(...COMPOSER_SECTIONS.filter((id) => record.sections[id] !== undefined));
            }
            const display = record.sections.display;
            if (display !== undefined) {
                const current = sources.display.read();
                const next = decodeStudioPreferences({ ...serializeStudioPreferences(current), ...display }, false);
                if (!deepEqual(current, next)) {
                    sources.display.write(next);
                    changed = true;
                }
                applied.push('display');
            }
            return { changed, appliedSections: applied, skippedValues: skipped };
        },
        dirtySections: (record) => {
            const defaults = snapshotComposer(state, createStudioDraft(), 'create').sections;
            const current = snapshotComposer(state, state.draft, state.mode).sections;
            const dirty = COMPOSER_SECTIONS.filter((id) => record.sections[id] !== undefined && !deepEqual(current[id], defaults[id]));
            return record.sections.display !== undefined && sources.display.hasChanges() ? [...dirty, 'display'] : dirty;
        }
    };
};

export { createStudioPresetPort };
export type { StudioDisplayStage };
