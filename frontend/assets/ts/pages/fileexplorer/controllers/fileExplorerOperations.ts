/* SoAI - File explorer page control layer operations [frontend/assets/ts/pages/fileexplorer/controllers/fileExplorerOperations.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { basenameVirtualPath, toVirtualPath, type FileExplorerRenameLeafError } from '@core/fileexplorerbrowser/paths.ts';
import { i18n } from '@core/i18n/index.ts';

const toFiles = (files: FileList): File[] => {
    const list = Array.from(files);
    if (list.length <= 0) {
        throw new Error('fileExplorer.upload requires at least one file');
    }
    return list;
};

const filenameFromPath = (path: string): string => {
    const filename = basenameVirtualPath(toVirtualPath(path));
    if (filename === '/') throw new Error('fileExplorer.path filename is required');
    return filename;
};

const resolveRenameLeafValidationMessage = (error: FileExplorerRenameLeafError): string => {
    if (error === 'required') {
        return i18n.t('fileExplorer.errors.renameNameRequired');
    }
    if (error === 'unchanged') {
        return i18n.t('fileExplorer.errors.renameNameUnchanged');
    }
    if (error === 'pathSeparator') {
        return i18n.t('fileExplorer.errors.renameNamePathSeparator');
    }
    return i18n.t('fileExplorer.errors.renameNameInvalid');
};

export { filenameFromPath, resolveRenameLeafValidationMessage, toFiles };
