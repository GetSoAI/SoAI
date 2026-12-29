/* SoAI - Studio draft image URL ownership [frontend/assets/ts/pages/studio/services/draftMediaDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError } from '@core/apiError.ts';
import type { ApiClient } from '@core/api/service.ts';
import { mapWithConcurrencyLimit } from '@core/concurrency/mapWithConcurrencyLimit.ts';
import type { StudioWorkspaceImageSelection } from '@pages/studio/contracts/imageInputDomain.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { i18n } from '@core/i18n/index.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { joinVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import type { StudioDraft, StudioImageSource, StudioMask, StudioSubmittedDraft } from '@pages/studio/contracts/sessionDomain.ts';

const INPUT_FOLDER = '/Studio/Inputs';
const NAME_HASH_LENGTH = 12;

type StudioImagePreview = { type: 'ready'; source: StudioImageSource } | { type: 'unreadable'; error: Error };

const previewStudioInput = async (file: File, id: string): Promise<StudioImagePreview> => {
    try {
        const bitmap = await createImageBitmap(file);
        const { width, height } = bitmap;
        bitmap.close();
        const url = URL.createObjectURL(file);
        return { type: 'ready', source: { id, name: file.name, src: url, width, height, path: null, sha256: null, sourceOutput: null, upload: 'uploading', file } };
    } catch (error) {
        return { type: 'unreadable', error: ensureError(error) };
    }
};

const previewStudioSelection = (files: readonly File[], nextId: () => string, isCurrent: () => boolean, references?: StudioWorkspaceImageSelection['references']): Promise<readonly (StudioImagePreview | null)[]> => {
    if (references !== undefined && files.some((file) => !references.has(file))) throw new TypeError('Studio workspace intake requires a reference for every file');
    return mapWithConcurrencyLimit(files, 1, async (file) => {
        if (!isCurrent()) return null;
        const preview = await previewStudioInput(file, nextId());
        const reference = references?.get(file);
        if (preview.type === 'ready' && reference !== undefined) Object.assign(preview.source, { ...reference, upload: 'ready' });
        return preview;
    });
};

const uploadStudioInput = async (file: File, signal: AbortSignal, fileExplorer: Pick<ApiClient['fileExplorer'], 'mkdir' | 'upload' | 'metadata'>, digest: (file: File, signal: AbortSignal) => Promise<string>, onAttempt?: () => void): Promise<string> => {
    throwIfAborted(signal);
    await fileExplorer.mkdir(INPUT_FOLDER, { signal });
    const dot = file.name.lastIndexOf('.');
    const stem = dot > 0 ? file.name.slice(0, dot) : file.name;
    const extension = dot > 0 ? file.name.slice(dot) : '';
    let candidate = file;
    for (;;) {
        throwIfAborted(signal);
        try {
            onAttempt?.();
            return (await fileExplorer.upload(candidate, INPUT_FOLDER, { signal })).path;
        } catch (error) {
            if (!(error instanceof APIError) || error.code !== 'file_destination_exists') throw error;
            const path = joinVirtualPath(INPUT_FOLDER, candidate.name);
            const sha256 = await digest(file, signal);
            if ((await fileExplorer.metadata(path, { includeHash: true, signal })).sha256 === sha256) return path;
            const name = `${stem}-${sha256.slice(0, NAME_HASH_LENGTH)}${extension}`;
            if (candidate.name === name) throw error;
            candidate = new File([file], name, { type: file.type });
        }
    }
};

const studioDraftSources = (draft: StudioSubmittedDraft): readonly StudioImageSource[] => (draft.upscale.source === null ? draft.references : [...draft.references, draft.upscale.source]);

const studioDraftSource = (draft: StudioDraft, id: string): StudioImageSource | null => studioDraftSources(draft).find((source) => source.id === id) ?? null;

const releaseStudioImageSource = (source: StudioImageSource | null): void => {
    if (source !== null && (source.file !== null || source.preview !== undefined) && source.src.startsWith('blob:')) URL.revokeObjectURL(source.src);
};

const releaseStudioMask = (mask: StudioMask | null): void => {
    if (mask?.overlay.startsWith('blob:')) URL.revokeObjectURL(mask.overlay);
};

const releaseUnusedDraftSources = (discarded: StudioDraft, retained: StudioDraft, releaseSource = releaseStudioImageSource): void => {
    if (discarded.mask?.overlay !== retained.mask?.overlay) releaseStudioMask(discarded.mask);
    const activeUrls = new Set(studioDraftSources(retained).map((source) => source.src));
    for (const source of studioDraftSources(discarded)) if (!activeUrls.has(source.src)) releaseSource(source);
};

const studioIntakeWarning = (rejected: number, unreadable: number, overflow: number, target: 'source' | 'references', capacity: number): string => {
    const notes = [rejected > 0 ? i18n.plural('studio.references.rejected', rejected, { count: i18n.formatNumber(rejected) }) : null, unreadable > 0 ? i18n.t('studio.references.unreadable') : null, overflow <= 0 ? null : target === 'source' ? i18n.t('studio.references.overflowSource') : capacity > 0 ? i18n.plural('studio.references.overflow', capacity, { count: i18n.formatNumber(capacity) }) : i18n.t('studio.references.full')].filter((note): note is string => note !== null);
    return notes.join(' ');
};

export { studioIntakeWarning, previewStudioInput, previewStudioSelection, releaseStudioImageSource, releaseStudioMask, releaseUnusedDraftSources, studioDraftSource, studioDraftSources, uploadStudioInput };
