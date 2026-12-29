/* SoAI - Preset library mutation terminal outcomes [frontend/assets/ts/core/presets/library/mutations.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError, isNetworkError, isRequestTimeoutError } from '@core/apiError.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PresetRecord, PresetSections } from '@core/presets/contracts.ts';
import type { PresetEndpoints } from '@core/presets/endpoints.ts';
import type { PresetLibraryDefinition } from '@core/presets/library/contracts.ts';
import { resolvePresetErrorStatus, type PresetErrorStatus } from '@core/presets/scopes.ts';
import { cloneJsonObject } from '@core/primitives/clone.ts';

type PresetMutationRequest<SectionId extends string> = Readonly<{ type: 'create'; name: string; sections: PresetSections<SectionId> }> | Readonly<{ type: 'rename'; presetId: string; expectedRevision: number; name: string }> | Readonly<{ type: 'replace'; presetId: string; expectedRevision: number; name: string; sections: PresetSections<SectionId> }> | Readonly<{ type: 'delete'; presetId: string; expectedRevision: number }>;

type PresetMutationFailure = PresetErrorStatus | 'not_found' | 'ambiguous' | 'failed';

type PresetMutationResult<SectionId extends string> = Readonly<{ status: 'committed'; record: PresetRecord<SectionId> | null }> | Readonly<{ status: PresetMutationFailure; error: Error }>;
type PresetResetResult = Readonly<{ status: 'committed'; deleted: number }> | Readonly<{ status: 'failed'; error: Error }>;
type PresetActionFailure = 'apply' | 'reset' | 'failed';

const clonePresetSections = <SectionId extends string>(sections: PresetSections<SectionId>, sectionIds: readonly SectionId[]): PresetSections<SectionId> => {
    const clone: PresetSections<SectionId> = {};
    for (const sectionId of sectionIds) {
        const section = sections[sectionId];
        if (section !== undefined) clone[sectionId] = cloneJsonObject(section);
    }
    return clone;
};

const clonePresetRecord = <SectionId extends string>(record: PresetRecord<SectionId>, sectionIds: readonly SectionId[]): PresetRecord<SectionId> => ({ ...record, sections: clonePresetSections(record.sections, sectionIds) });

const reconcileCommittedPresetRecord = <SectionId extends string>(records: readonly PresetRecord<SectionId>[], committed: PresetRecord<SectionId>, sectionIds: readonly SectionId[]): readonly PresetRecord<SectionId>[] => {
    const index = records.findIndex((record) => record.id === committed.id);
    if (index < 0) return [clonePresetRecord(committed, sectionIds), ...records];
    const previous = records[index];
    const reconciled = records.map((record) => (record.id === committed.id ? clonePresetRecord(committed, sectionIds) : record));
    if (previous && committed.modifiedAtMs > previous.modifiedAtMs) return [clonePresetRecord(committed, sectionIds), ...reconciled.filter((record) => record.id !== committed.id)];
    return reconciled;
};

const translatePresetMutationFailure = (status: PresetMutationFailure): string => {
    if (status === 'name_conflict') return i18n.t('presets.library.errors.name_conflict');
    if (status === 'revision_conflict') return i18n.t('presets.library.errors.revision_conflict');
    if (status === 'revision_exhausted') return i18n.t('presets.library.errors.revision_exhausted');
    if (status === 'limit_reached') return i18n.t('presets.library.errors.limit_reached');
    if (status === 'corrupt_record') return i18n.t('presets.library.errors.corrupt_record');
    if (status === 'not_found') return i18n.t('presets.library.errors.not_found');
    if (status === 'ambiguous') return i18n.t('presets.library.errors.ambiguous');
    return i18n.t('presets.library.errors.failed');
};

const classifyMutationError = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, error: Error): PresetMutationResult<SectionId> => {
    if (isNetworkError(error) || isRequestTimeoutError(error)) return { status: 'ambiguous', error };
    if (!(error instanceof APIError)) return { status: 'failed', error };
    if (error.status === 404) return { status: 'not_found', error };
    return { status: resolvePresetErrorStatus(definition.scope, error.code) ?? 'failed', error };
};

const executePresetMutation = async <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, api: PresetEndpoints<SectionId>, request: PresetMutationRequest<SectionId>): Promise<PresetMutationResult<SectionId>> => {
    try {
        if (request.type === 'create') return { status: 'committed', record: await api.create({ name: request.name, sections: request.sections }) };
        if (request.type === 'rename') return { status: 'committed', record: await api.rename(request.presetId, { expectedRevision: request.expectedRevision, name: request.name }) };
        if (request.type === 'replace') return { status: 'committed', record: await api.replace(request.presetId, { expectedRevision: request.expectedRevision, name: request.name, sections: request.sections }) };
        await api.delete(request.presetId, request.expectedRevision);
        return { status: 'committed', record: null };
    } catch (error) {
        return classifyMutationError(definition, ensureError(error));
    }
};

const executePresetReset = async <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, api: PresetEndpoints<SectionId>): Promise<PresetResetResult> => {
    try {
        return { status: 'committed', deleted: (await api.reset()).deleted };
    } catch (error) {
        const failure = ensureError(error);
        errorHandler.error(definition.diagnosticsModule, 'Preset library reset failed', failure);
        return { status: 'failed', error: failure };
    }
};

const translateActionFailure = (failure: PresetActionFailure): string => {
    if (failure === 'reset') return i18n.t('presets.library.resetFailed');
    if (failure === 'apply') return i18n.t('presets.library.applyFailed');
    return i18n.t('presets.library.errors.failed');
};

const reportPresetActionFailure = <Failure>(diagnosticsModule: string, error: Failure, diagnostic: string, failure: PresetActionFailure, show: (message: string) => void): void => {
    errorHandler.error(diagnosticsModule, diagnostic, ensureError(error));
    show(translateActionFailure(failure));
};

export { clonePresetRecord, clonePresetSections, executePresetMutation, executePresetReset, reconcileCommittedPresetRecord, reportPresetActionFailure, translatePresetMutationFailure };
export type { PresetMutationRequest, PresetMutationResult };
