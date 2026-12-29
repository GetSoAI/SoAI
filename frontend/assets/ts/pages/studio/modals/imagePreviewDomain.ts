/* SoAI - Studio image preview file capabilities [frontend/assets/ts/pages/studio/modals/imagePreviewDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { downloadAuthenticatedResponse } from '@core/api/authenticatedDownload.ts';
import { createAbortError, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { buildFileExplorerDeepLink, fileExplorerRevealTarget } from '@core/fileexplorerbrowser/deepLinks.ts';
import { downloadFileExplorerPath } from '@core/fileexplorerbrowser/pathDownload.ts';
import { downloadBlob, sanitizeDownloadFilename } from '@core/primitives/download.ts';
import { createMediaContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import type { ContentPreviewMediaRequest, ContentPreviewShareSource } from '@core/ui/modals/contentpreview/types.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';

type StudioArtifactIdentity = Readonly<{ taskId: string; index: number }>;
type StudioImagePreviewSource = Readonly<{ path: string | null; shareSource: ContentPreviewShareSource | null }> & ({ type: 'artifact'; identity: StudioArtifactIdentity; bytes: Blob } | { type: 'local'; file: File } | { type: 'workspace'; path: string; url: string });
type StudioImagePreviewOptions = Pick<ContentPreviewMediaRequest, 'title' | 'headerDescription' | 'imageMetadata' | 'imageNavigation' | 'imageComparison' | 'imageActions' | 'imageEdit' | 'resolveWorkspacePath' | 'studioEdit'>;

const NO_STUDIO_IMAGE_EDITING: Pick<StudioImagePreviewOptions, 'imageEdit' | 'studioEdit'> = Object.freeze({ imageEdit: 'unavailable', studioEdit: 'unavailable' });

const requireCurrent = (host: StudioPageHost, signal: AbortSignal): void => {
    if (!host.isCurrent()) throw createAbortError();
    throwIfAborted(signal);
};

const downloadStudioArtifact = async (host: StudioPageHost, identity: StudioArtifactIdentity, signal?: AbortSignal): Promise<boolean> =>
    await runWithAbortSignalScope([host.signal(), signal], async (activeSignal) => {
        requireCurrent(host, activeSignal);
        const response = await host.api.studio.output(identity.taskId, identity.index, { signal: activeSignal });
        requireCurrent(host, activeSignal);
        return (await downloadAuthenticatedResponse(response, { requireFilename: true, signal: activeSignal })) !== '';
    });

const studioArtifactShareSource = (identity: StudioArtifactIdentity): ContentPreviewShareSource => ({ type: 'studio', taskId: identity.taskId, outputIndex: identity.index });
const studioWorkspaceShareSource = (path: string | null): ContentPreviewShareSource | null => (path === null ? null : { type: 'workspace', path });

const createStudioImagePreview = (host: StudioPageHost, source: StudioImagePreviewSource, options: StudioImagePreviewOptions): ContentPreviewMediaRequest => {
    const path = source.path;
    const bytes = source.type === 'artifact' ? source.bytes : source.type === 'local' ? source.file : null;
    const sourceUrl = source.type === 'workspace' ? source.url : URL.createObjectURL(source.type === 'artifact' ? source.bytes : source.file);
    let released = false;
    const release = (): void => {
        if (released || bytes === null) return;
        released = true;
        URL.revokeObjectURL(sourceUrl);
    };
    try {
        return createMediaContentPreviewRequest({
            ...options,
            owner: host.owner,
            scope: 'studio',
            type: 'image',
            sourceUrl,
            onSourceUrlRelease: bytes === null ? null : release,
            sourceReference: path === null ? null : { type: 'path', value: path },
            openSourceUrl: path === null ? null : buildFileExplorerDeepLink(fileExplorerRevealTarget(path)),
            shareSource: source.shareSource,
            onRequestDownload: async (signal) => {
                if (source.type === 'artifact') {
                    if (!(await downloadStudioArtifact(host, source.identity, signal))) throw new Error('Studio artifact download filename is unavailable');
                    return;
                }
                await runWithAbortSignalScope([host.signal(), signal], async (activeSignal) => {
                    requireCurrent(host, activeSignal);
                    if (source.type === 'workspace') await downloadFileExplorerPath(host.api.fileExplorer, source.path, { signal: activeSignal, isCurrent: () => host.isCurrent() });
                    else downloadBlob(source.file, sanitizeDownloadFilename(source.file.name, 'download'));
                });
            }
        });
    } catch (error) {
        release();
        throw error;
    }
};

export { createStudioImagePreview, NO_STUDIO_IMAGE_EDITING, downloadStudioArtifact, studioArtifactShareSource, studioWorkspaceShareSource };
