/* SoAI - File explorer entry icon resolution [frontend/assets/ts/core/fileexplorerbrowser/entryIconResolution.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveExactFileEntryIconName, resolveExtensionFileEntryIconName, type FileEntryIconName, type PackageFileEntryIconName } from '@core/fileexplorerbrowser/entryIconMappings.ts';
import { resolveFileEntryName } from '@core/fileexplorerbrowser/entryNameResolution.ts';
import { classifyFileBrowserMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import type { FileBrowserMediaType, FileEntryIconDescriptor } from '@core/fileexplorerbrowser/types.ts';
import type { FileHeroIconName } from '@core/ui/icons/heroIcons.ts';

const FOLDER_ICON: FileEntryIconName = 'folder';
const DEFAULT_FILE_ICON: FileEntryIconName = 'file-generic';

const MIME_TYPE_ICON: Readonly<Record<FileBrowserMediaType, FileEntryIconName>> = {
    image: 'file-image',
    audio: 'file-audio',
    video: 'file-video',
    text: 'file-text',
    document: 'file-document',
    file: DEFAULT_FILE_ICON
};

const PACKAGE_FILE_HERO_ICONS: Readonly<Record<PackageFileEntryIconName, FileHeroIconName>> = {
    'model-default': 'file-binary',
    plugin: 'file-archive'
};

const isPackageFileEntryIconName = (iconName: FileEntryIconName): iconName is PackageFileEntryIconName => iconName === 'model-default' || iconName === 'plugin';

const resolveFileEntryIconName = (entry: FileEntryIconDescriptor): FileEntryIconName => {
    if (entry.isDirectory) {
        return FOLDER_ICON;
    }
    const name = resolveFileEntryName(entry);
    const exact = resolveExactFileEntryIconName(name.lowerName);
    if (exact !== null) {
        return exact;
    }
    const extension = resolveExtensionFileEntryIconName(name.extension);
    if (extension !== null) {
        return extension;
    }
    return MIME_TYPE_ICON[classifyFileBrowserMimeType(name.mimeType)];
};

const resolveFileEntryHeroIconName = (iconName: FileEntryIconName): FileHeroIconName => (isPackageFileEntryIconName(iconName) ? PACKAGE_FILE_HERO_ICONS[iconName] : iconName);

export { resolveFileEntryIconName, resolveFileEntryHeroIconName };
