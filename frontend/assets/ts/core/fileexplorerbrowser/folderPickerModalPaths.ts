/* SoAI - Shared file explorer browser folder picker modal paths [frontend/assets/ts/core/fileexplorerbrowser/folderPickerModalPaths.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parentVirtualPath, resolveAbsolutePath, resolveVirtualPathFromAbsolute } from '@core/fileexplorerbrowser/paths.ts';
import type { DirectoryBrowserSelection } from '@core/fileexplorerbrowser/service.ts';

type FolderPickerSelectionResult = {
    resultType: 'selected';
    virtualPath: string;
    absolutePath: string | null;
    workspacePathResolved: string | null;
};

const resolveFolderPickerSelection = (selection: DirectoryBrowserSelection): FolderPickerSelectionResult => ({
    resultType: 'selected',
    virtualPath: selection.path,
    absolutePath: resolveAbsolutePath(selection.rootPath, selection.path),
    workspacePathResolved: selection.rootPath
});

const resolveFolderPickerParentLocation = (rootPath: string | null, location: string): string | null => {
    if (rootPath === null) return null;
    const virtualPath = resolveVirtualPathFromAbsolute(rootPath, location);
    return virtualPath === null || virtualPath === '/' ? null : resolveAbsolutePath(rootPath, parentVirtualPath(virtualPath));
};

export { resolveFolderPickerParentLocation, resolveFolderPickerSelection };
export type { FolderPickerSelectionResult };
