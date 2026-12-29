/* SoAI - Studio workspace image acquisition for Browse and SoAI links [frontend/assets/ts/pages/studio/services/workspaceImageIntakeDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import { normalizeVirtualPathSegments } from '@core/fileexplorerbrowser/paths.ts';
import { i18n } from '@core/i18n/index.ts';
import type { SoaiPathTokenText } from '@core/soailinks/codec.ts';
import type { StudioImageIntake } from '@pages/studio/contracts/imageInputDomain.ts';
import type { StudioImageSource } from '@pages/studio/contracts/sessionDomain.ts';
import { previewStudioSelection } from '@pages/studio/services/draftMediaDomain.ts';

type WorkspaceApi = StudioPageHost['api']['fileExplorer'];
type ImageDigest = (file: File, signal: AbortSignal) => Promise<string>;

interface WorkspaceImage {
    readonly path: string;
    readonly name: string;
    readonly mimeType: string;
}

interface WorkspaceSelection {
    readonly signal: AbortSignal;
    isCurrent(): boolean;
}

const downloadWorkspaceImage = async (api: Pick<WorkspaceApi, 'download'>, digest: ImageDigest, image: WorkspaceImage, selection: WorkspaceSelection): Promise<{ file: File; reference: { path: string; sha256: string } } | null> => {
    if (!selection.isCurrent()) return null;
    const response = await api.download(image.path, { signal: selection.signal });
    if (!selection.isCurrent()) return null;
    const file = new File([response.body], image.name, { type: image.mimeType });
    return { file, reference: { path: image.path, sha256: await digest(file, selection.signal) } };
};

const acquireWorkspaceImages = async (api: Pick<WorkspaceApi, 'download'>, intake: StudioImageIntake, digest: ImageDigest, images: readonly WorkspaceImage[], selection: WorkspaceSelection): Promise<boolean> => {
    const references = new Map<File, { path: string; sha256: string }>();
    for (const image of images.slice(0, intake.capacity)) {
        const downloaded = await downloadWorkspaceImage(api, digest, image, selection);
        if (downloaded === null) return false;
        references.set(downloaded.file, downloaded.reference);
    }
    return selection.isCurrent() && (await intake.acquire([...references.keys()], { references, overflow: Math.max(0, images.length - intake.capacity) }, selection.isCurrent));
};

const resolveWorkspaceImageLinks = async (api: Pick<WorkspaceApi, 'batchMetadata'>, tokens: readonly Pick<SoaiPathTokenText, 'virtualPath'>[], intake: Pick<StudioImageIntake, 'types'>, selection: WorkspaceSelection, reportWarning: (message: string) => void): Promise<readonly WorkspaceImage[] | null> => {
    const paths = new Set<string>();
    for (const token of tokens) {
        const path = normalizeVirtualPathSegments(token.virtualPath);
        if (path === null || path === '/') {
            reportWarning(i18n.t('chat.inlinePreviews.invalidReferenceMessage'));
            return null;
        }
        paths.add(path);
    }
    if (!selection.isCurrent()) return null;
    const response = await api.batchMetadata([...paths], { signal: selection.signal });
    if (!selection.isCurrent()) return null;
    const records = new Map(response.results.map((result) => [result.path, result]));
    const images: WorkspaceImage[] = [];
    for (const path of paths) {
        const result = records.get(path);
        const file = result?.metadata;
        if (result?.success !== true || file == null || file.path !== path) {
            reportWarning(i18n.t('chat.inlinePreviews.invalidReferenceMessage'));
            return null;
        }
        if (file.isDirectory || !intake.types.includes(file.mimeType)) {
            reportWarning(i18n.t('studio.references.soaiLinkHint'));
            return null;
        }
        images.push(file);
    }
    return images;
};

const loadWorkspaceImageSource = async (api: Pick<WorkspaceApi, 'batchMetadata' | 'download'>, path: string, types: readonly string[], digest: ImageDigest, nextId: () => string, selection: WorkspaceSelection, reportWarning: (message: string) => void): Promise<StudioImageSource | null> => {
    const [image] = (await resolveWorkspaceImageLinks(api, [{ virtualPath: path }], { types }, selection, reportWarning)) ?? [];
    if (image === undefined) return null;
    const downloaded = await downloadWorkspaceImage(api, digest, image, selection);
    if (downloaded === null) return null;
    const [preview] = await previewStudioSelection([downloaded.file], nextId, selection.isCurrent, new Map([[downloaded.file, downloaded.reference]]));
    if (preview?.type === 'unreadable') reportWarning(i18n.t('studio.references.unreadable'));
    return preview?.type === 'ready' ? preview.source : null;
};

export { acquireWorkspaceImages, loadWorkspaceImageSource, resolveWorkspaceImageLinks };
